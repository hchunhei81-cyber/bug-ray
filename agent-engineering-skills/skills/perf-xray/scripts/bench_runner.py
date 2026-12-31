#!/usr/bin/env python3
"""
Perf-XRay Benchmark Runner (bench_runner.py)
Zero-dependency CLI & Python-callable micro-benchmark A/B comparator.

Measures across configurable warmup + timed runs:
  - Mean, P50 (Median), P95, Min, Max, StdDev wall-clock latency (ms)
  - Peak child RSS memory (KB / MB) via an internal stdlib wrapper (`resource` / `tracemalloc`)
  - Percentage delta, speedup factor, and two-sample Welch's t-statistic for
    statistical significance filtering (guards against single-run noise illusions).

Usage examples:
  # Single baseline profile:
  python3 bench_runner.py --baseline "python3 script_v1.py" --runs 10 --warmup 2

  # Head-to-head A/B comparison:
  python3 bench_runner.py --baseline "python3 slow.py" --candidate "python3 fast.py" --runs 10 --json

  # Direct Python callable comparison (`module_or_path:func_name`):
  python3 bench_runner.py --py-baseline "my_mod.py:solve_v1" --py-candidate "my_mod.py:solve_v2" --runs 20
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import statistics
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

# Internal child probe snippet to measure exact child command Peak RSS on Unix/macOS
CHILD_PROBE_CODE = r"""
import json, subprocess, sys, time
try:
    import resource
except ImportError:
    resource = None

cmd = sys.argv[1]
t0 = time.perf_counter()
proc = subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
elapsed_ms = (time.perf_counter() - t0) * 1000.0

peak_kb = 0.0
if resource is not None:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    raw_rss = float(usage.ru_maxrss)
    # macOS/BSD reports ru_maxrss in bytes; Linux reports in kilobytes
    if sys.platform == "darwin":
        peak_kb = raw_rss / 1024.0
    else:
        peak_kb = raw_rss

if proc.returncode != 0:
    err_text = proc.stderr.decode("utf-8", errors="replace").strip()
    print(json.dumps({"ok": False, "returncode": proc.returncode, "stderr": err_text[:500]}))
    sys.exit(proc.returncode)

print(json.dumps({"ok": True, "ms": elapsed_ms, "peak_kb": peak_kb}))
"""


def percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    weight = pos - lo
    return sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight


def summarize_samples(label: str, times_ms: List[float], mem_kbs: List[float]) -> Dict[str, object]:
    ordered = sorted(times_ms)
    mean_ms = statistics.mean(ordered)
    stdev_ms = statistics.stdev(ordered) if len(ordered) >= 2 else 0.0
    p50_ms = percentile(ordered, 50.0)
    p95_ms = percentile(ordered, 95.0)
    peak_kb = max(mem_kbs) if mem_kbs else 0.0
    mean_kb = statistics.mean(mem_kbs) if mem_kbs else 0.0
    return {
        "label": label,
        "runs": len(ordered),
        "mean_ms": round(mean_ms, 3),
        "p50_ms": round(p50_ms, 3),
        "p95_ms": round(p95_ms, 3),
        "min_ms": round(ordered[0], 3),
        "max_ms": round(ordered[-1], 3),
        "stddev_ms": round(stdev_ms, 3),
        "peak_rss_kb": round(peak_kb, 1),
        "peak_rss_mb": round(peak_kb / 1024.0, 3),
        "mean_rss_kb": round(mean_kb, 1),
        "samples_ms": [round(v, 3) for v in times_ms],
    }


def run_cli_benchmark(cmd: str, runs: int, warmup: int, timeout_sec: int) -> Tuple[List[float], List[float]]:
    times_ms: List[float] = []
    mem_kbs: List[float] = []
    total_iters = warmup + runs

    for i in range(total_iters):
        proc = subprocess.run(
            [sys.executable, "-c", CHILD_PROBE_CODE, cmd],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        out_line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
        try:
            data = json.loads(out_line) if out_line else {}
        except json.JSONDecodeError:
            data = {}

        if proc.returncode != 0 or not data.get("ok"):
            stderr_msg = data.get("stderr") or proc.stderr.strip() or f"exit code {proc.returncode}"
            raise RuntimeError(f"Command failed (`{cmd}`): {stderr_msg}")

        if i >= warmup:
            times_ms.append(float(data["ms"]))
            mem_kbs.append(float(data.get("peak_kb", 0.0)))

    return times_ms, mem_kbs


def load_python_callable(spec: str) -> Callable[[], object]:
    if ":" not in spec:
        raise ValueError(f"Invalid callable spec `{spec}` — expected `path/to/file.py:func_name`")
    mod_part, fn_name = spec.rsplit(":", 1)
    fpath = Path(mod_part).resolve()
    if fpath.exists():
        mod_spec = importlib.util.spec_from_file_location(f"_bench_{fpath.stem}", str(fpath))
        if mod_spec is None or mod_spec.loader is None:
            raise RuntimeError(f"Cannot load Python module from {fpath}")
        module = importlib.util.module_from_spec(mod_spec)
        sys.path.insert(0, str(fpath.parent))
        mod_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(mod_part)

    fn = getattr(module, fn_name, None)
    if not callable(fn):
        raise ValueError(f"`{fn_name}` is not a callable function in `{mod_part}`")
    return fn


def run_callable_benchmark(spec: str, runs: int, warmup: int) -> Tuple[List[float], List[float]]:
    fn = load_python_callable(spec)
    times_ms: List[float] = []
    mem_kbs: List[float] = []

    for i in range(warmup + runs):
        tracemalloc.start()
        t0 = time.perf_counter()
        fn()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        if i >= warmup:
            times_ms.append(elapsed_ms)
            mem_kbs.append(peak_bytes / 1024.0)

    return times_ms, mem_kbs


def compute_comparison(
    base_stats: Dict[str, object],
    cand_stats: Dict[str, object],
    base_samples: List[float],
    cand_samples: List[float],
) -> Dict[str, object]:
    b_mean = float(base_stats["mean_ms"])
    c_mean = float(cand_stats["mean_ms"])
    b_p50 = float(base_stats["p50_ms"])
    c_p50 = float(cand_stats["p50_ms"])
    b_p95 = float(base_stats["p95_ms"])
    c_p95 = float(cand_stats["p95_ms"])
    b_mem = float(base_stats["peak_rss_kb"])
    c_mem = float(cand_stats["peak_rss_kb"])

    def pct_delta(before: float, after: float) -> float:
        if before <= 1e-9:
            return 0.0
        return round(((after - before) / before) * 100.0, 2)

    mean_delta_pct = pct_delta(b_mean, c_mean)
    p50_delta_pct = pct_delta(b_p50, c_p50)
    p95_delta_pct = pct_delta(b_p95, c_p95)
    mem_delta_pct = pct_delta(b_mem, c_mem)
    speedup = round(b_mean / c_mean, 3) if c_mean > 1e-9 else 1.0

    # Two-sample Welch's t-statistic: positive t => candidate is faster (b_mean > c_mean)
    welch_t = 0.0
    n1, n2 = len(base_samples), len(cand_samples)
    if n1 >= 2 and n2 >= 2:
        v1 = statistics.variance(base_samples)
        v2 = statistics.variance(cand_samples)
        denom = math.sqrt((v1 / n1) + (v2 / n2))
        if denom > 1e-12:
            welch_t = round((b_mean - c_mean) / denom, 3)

    is_significant = abs(welch_t) >= 2.05 and abs(mean_delta_pct) >= 3.0
    if is_significant and welch_t > 0:
        verdict = "SIGNIFICANT_FASTER"
    elif is_significant and welch_t < 0:
        verdict = "SIGNIFICANT_REGRESSION"
    else:
        verdict = "INCONCLUSIVE_NOISE"

    return {
        "mean_delta_pct": mean_delta_pct,
        "p50_delta_pct": p50_delta_pct,
        "p95_delta_pct": p95_delta_pct,
        "peak_mem_delta_pct": mem_delta_pct,
        "speedup_x": speedup,
        "welch_t_stat": welch_t,
        "statistically_significant": is_significant,
        "verdict": verdict,
    }


def fmt_pct(val: float) -> str:
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.2f}%"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Perf-XRay Benchmark Runner: compare baseline vs candidate latency, P95, memory & significance."
    )
    parser.add_argument("--baseline", type=str, help="Baseline shell command.")
    parser.add_argument("--candidate", type=str, help="Candidate shell command (optional for baseline-only mode).")
    parser.add_argument("--py-baseline", type=str, help="Baseline Python callable (`file.py:func`).")
    parser.add_argument("--py-candidate", type=str, help="Candidate Python callable (`file.py:func`).")
    parser.add_argument("--runs", type=int, default=10, help="Number of measured runs (default: 10).")
    parser.add_argument("--warmup", type=int, default=2, help="Number of unmeasured warmup runs (default: 2).")
    parser.add_argument("--timeout", type=int, default=60, help="Per-run timeout in seconds (default: 60).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    use_py = bool(args.py_baseline)
    if not args.baseline and not args.py_baseline:
        parser.error("Provide either --baseline '<cmd>' or --py-baseline 'file.py:func'.")
    if args.runs < 1:
        parser.error("--runs must be >= 1.")

    try:
        if use_py:
            b_label = args.py_baseline
            b_times, b_mems = run_callable_benchmark(b_label, args.runs, args.warmup)
            c_label = args.py_candidate
            c_times, c_mems = (
                run_callable_benchmark(c_label, args.runs, args.warmup) if c_label else ([], [])
            )
        else:
            b_label = args.baseline
            b_times, b_mems = run_cli_benchmark(b_label, args.runs, args.warmup, args.timeout)
            c_label = args.candidate
            c_times, c_mems = (
                run_cli_benchmark(c_label, args.runs, args.warmup, args.timeout)
                if c_label
                else ([], [])
            )
    except Exception as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"[bench_runner] ERROR: {exc}", file=sys.stderr)
        return 1

    base_summary = summarize_samples(b_label, b_times, b_mems)
    cand_summary = summarize_samples(c_label, c_times, c_mems) if c_times else None
    comp = (
        compute_comparison(base_summary, cand_summary, b_times, c_times)
        if cand_summary is not None
        else None
    )

    if args.json:
        payload: Dict[str, object] = {
            "mode": "python_callable_tracemalloc" if use_py else "cli_subprocess_rss",
            "runs": args.runs,
            "warmup": args.warmup,
            "baseline": base_summary,
            "candidate": cand_summary,
            "comparison": comp,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    mem_title = "Peak Heap (KB)" if use_py else "Peak RSS (KB)"
    print(f"=== Perf-XRay Benchmark Report | Runs: {args.runs} | Warmup: {args.warmup} ===")
    print(f"Baseline : {b_label}")
    if cand_summary is not None:
        print(f"Candidate: {c_label}")
    print("-" * 86)

    if cand_summary is None:
        print(
            f"Mean={base_summary['mean_ms']} ms | P50={base_summary['p50_ms']} ms | "
            f"P95={base_summary['p95_ms']} ms | StdDev={base_summary['stddev_ms']} ms | "
            f"{mem_title}={base_summary['peak_rss_kb']}"
        )
        return 0

    assert comp is not None
    print(f"{'Metric':<22} {'Baseline':>14} {'Candidate':>14} {'Delta (%)':>14} {'Note':>16}")
    print("-" * 86)
    print(
        f"{'Mean Latency (ms)':<22} {base_summary['mean_ms']:>14.3f} {cand_summary['mean_ms']:>14.3f} "
        f"{fmt_pct(float(comp['mean_delta_pct'])):>14} {str(comp['speedup_x']) + 'x':>16}"
    )
    print(
        f"{'P50 Median (ms)':<22} {base_summary['p50_ms']:>14.3f} {cand_summary['p50_ms']:>14.3f} "
        f"{fmt_pct(float(comp['p50_delta_pct'])):>14} {'':>16}"
    )
    print(
        f"{'P95 Tail (ms)':<22} {base_summary['p95_ms']:>14.3f} {cand_summary['p95_ms']:>14.3f} "
        f"{fmt_pct(float(comp['p95_delta_pct'])):>14} {'':>16}"
    )
    print(
        f"{'StdDev (ms)':<22} {base_summary['stddev_ms']:>14.3f} {cand_summary['stddev_ms']:>14.3f} {'—':>14} {'':>16}"
    )
    print(
        f"{mem_title:<22} {base_summary['peak_rss_kb']:>14.1f} {cand_summary['peak_rss_kb']:>14.1f} "
        f"{fmt_pct(float(comp['peak_mem_delta_pct'])):>14} {'':>16}"
    )
    print("-" * 86)
    print(
        f"Statistical Verdict: {comp['verdict']} (Welch t = {comp['welch_t_stat']}, significant = {comp['statistically_significant']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
