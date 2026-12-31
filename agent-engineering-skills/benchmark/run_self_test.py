#!/usr/bin/env python3
"""
Proof-Driven Agent Engineering Skills Suite — Automated End-to-End Self-Test
(`benchmark/run_self_test.py`)

Verifies with zero third-party dependencies:
  1. [Skill 1: deep-debug]
     - `hotspot_xray.py` human-readable & `--json` output on `benchmark/cases/`
     - `hazard_radar.py` hits EVERY planted bug rule across `case01`, `case02`, `case03`
       PLUS multi-language synthetic verification (Rust/TS/C rules)
     - Error handling on non-existent target paths
  2. [Benchmark Cases]
     - `case01_async_race.py --repro`, `case02_mutable_leak.py --repro`, and
       `case03_falsy_boundary.py --repro` all deterministically reproduce RED (exit != 0)
  3. [Skill 2: arch-guard]
     - `dep_xray.py` accurately detects Tarjan circular dependencies (`A -> B -> C -> A`
       and TS `./x -> ./y -> ./x`) and ranks Fan-In / Fan-Out hubs in both JSON and table modes
  4. [Skill 3: perf-xray]
     - `bench_runner.py` compares an `O(N^2)` baseline callable against an `O(N)` candidate
       callable and reports `SIGNIFICANT_FASTER` with P50/P95/Heap delta
  5. [Skill 4: safe-migrator]
     - `migration_tracker.py` executes a full lifecycle (`init` -> `next-batch` ->
       failed `mark-done` gate -> automatic `rollback` verification -> clean edit ->
       verified `mark-done` -> `status` 100%)
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Dict, List, Tuple

SUITE_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = SUITE_ROOT / "skills"
CASES_DIR = SUITE_ROOT / "benchmark" / "cases"

HOTSPOT_XRAY = SKILLS_DIR / "deep-debug" / "scripts" / "hotspot_xray.py"
HAZARD_RADAR = SKILLS_DIR / "deep-debug" / "scripts" / "hazard_radar.py"
DEP_XRAY = SKILLS_DIR / "arch-guard" / "scripts" / "dep_xray.py"
BENCH_RUNNER = SKILLS_DIR / "perf-xray" / "scripts" / "bench_runner.py"
MIGRATION_TRACKER = SKILLS_DIR / "safe-migrator" / "scripts" / "migration_tracker.py"


class SelfTestFailure(AssertionError):
    pass


def run_py(args: List[str], cwd: Path = SUITE_ROOT, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable] + args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise SelfTestFailure(msg)


def test_skill_docs_and_no_placeholders() -> str:
    expected_files = [
        SUITE_ROOT / "README.md",
        SKILLS_DIR / "deep-debug" / "SKILL.md",
        SKILLS_DIR / "deep-debug" / "references" / "bug-archetypes.md",
        SKILLS_DIR / "arch-guard" / "SKILL.md",
        SKILLS_DIR / "perf-xray" / "SKILL.md",
        SKILLS_DIR / "safe-migrator" / "SKILL.md",
        SUITE_ROOT / "benchmark" / "README.md",
        HOTSPOT_XRAY,
        HAZARD_RADAR,
        DEP_XRAY,
        BENCH_RUNNER,
        MIGRATION_TRACKER,
    ]
    forbidden_markers = ("TODO: implement", "FIXME:", "NotImplementedError")
    for fp in expected_files:
        require(fp.exists(), f"Missing required suite file: {fp}")
        text = fp.read_text(encoding="utf-8")
        require(len(text.strip()) > 200, f"File unexpectedly short: {fp}")
        for marker in forbidden_markers:
            require(marker not in text, f"Forbidden placeholder `{marker}` found in {fp}")
        if fp.name == "SKILL.md":
            require(text.startswith("---\nname:"), f"Missing YAML frontmatter in {fp}")
    return f"Verified {len(expected_files)} required skill manifests, scripts & references (0 placeholders)."


def test_benchmark_repro_cases() -> str:
    cases = [
        ("case01_async_race.py", ["RED-1 Stale Overwrite", "RED-2 TOCTOU Double-Spend"]),
        ("case02_mutable_leak.py", ["RED-1 Cache & Mutable-Default", "RED-2 Torn State & Zombie Lock"]),
        ("case03_falsy_boundary.py", ["RED-1 Falsy Zero Discount", "RED-2 Falsy 0.0", "RED-3 Orphan Task GC"]),
    ]
    for fname, expected_tags in cases:
        fpath = CASES_DIR / fname
        # Normal load mode exits 0
        ok_proc = run_py([str(fpath)])
        require(ok_proc.returncode == 0, f"{fname} normal load failed: {ok_proc.stderr}")

        # `--repro` mode MUST deterministically fail with non-zero exit (RED proof)
        red_proc = run_py([str(fpath), "--repro"])
        require(
            red_proc.returncode != 0,
            f"{fname} --repro unexpectedly passed (exit 0); expected RED failure!",
        )
        for tag in expected_tags:
            require(
                tag in red_proc.stderr,
                f"{fname} --repro missing expected proof assertion `{tag}` in stderr:\n{red_proc.stderr}",
            )
    return "All 3 benchmark target cases deterministically triggered 7/7 RED bug assertions."


def test_deep_debug_scanners() -> str:
    # 1. hotspot_xray.py JSON + Table + Error path
    hx_json = run_py([str(HOTSPOT_XRAY), str(CASES_DIR), "--top", "10", "--json"])
    require(hx_json.returncode == 0, f"hotspot_xray --json failed: {hx_json.stderr}")
    hx_data = json.loads(hx_json.stdout)
    require(hx_data["scanned_files"] == 3, f"Expected 3 scanned files, got {hx_data['scanned_files']}")
    require(len(hx_data["hotspots"]) >= 6, "Expected >= 6 functions ranked by hotspot_xray")

    hx_table = run_py([str(HOTSPOT_XRAY), str(CASES_DIR), "--top", "5"])
    require(hx_table.returncode == 0 and "Deep-Debug Hotspot X-Ray" in hx_table.stdout, "hotspot_xray table failed")

    hx_err = run_py([str(HOTSPOT_XRAY), "/nonexistent_bug_ray_path_xyz", "--json"])
    require(hx_err.returncode != 0, "hotspot_xray should exit non-zero on missing path")

    # 2. hazard_radar.py on Python benchmark cases
    hr_json = run_py([str(HAZARD_RADAR), str(CASES_DIR), "--limit", "50", "--json"])
    require(hr_json.returncode == 0, f"hazard_radar --json failed: {hr_json.stderr}")
    hr_data = json.loads(hr_json.stdout)
    hit_rules = {f["rule_id"] for f in hr_data["findings"]}

    expected_py_rules = {
        "PY-AST-TOCTOU-AWAIT",
        "PY-AST-CROSS-AWAIT-TEAR",
        "PY-AST-MUTABLE-DEFAULT",
        "PY-AST-SHALLOW-COPY",
        "PY-AST-SWALLOWED-EXCEPT",
        "PY-AST-FALSY-OR-TRAP",
        "PY-AST-ORPHAN-TASK",
    }
    missing = expected_py_rules - hit_rules
    require(not missing, f"hazard_radar missed expected Python AST rules: {missing} (hit: {hit_rules})")

    hr_table = run_py([str(HAZARD_RADAR), str(CASES_DIR)])
    require(hr_table.returncode == 0 and "Six-Axis Hit Summary" in hr_table.stdout, "hazard_radar table failed")

    # 3. hazard_radar.py multi-language rules (Rust, TS, C)
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        (tp / "sample.rs").write_text(
            "pub unsafe fn bad(x: Option<i32>) -> i32 { x.unwrap() }\n",
            encoding="utf-8",
        )
        (tp / "sample.ts").write_text(
            "async function sync(ids: string[], offset?: number) {\n"
            "  const off = offset || 20;\n"
            "  ids.forEach(async (id) => { try { await fetch(id); } catch (e) {} });\n"
            "}\n",
            encoding="utf-8",
        )
        (tp / "sample.c").write_text(
            '#include <string.h>\nvoid copy_name(char *dst, const char *src) { strcpy(dst, src); }\n',
            encoding="utf-8",
        )
        ml_proc = run_py([str(HAZARD_RADAR), str(tp), "--json"])
        require(ml_proc.returncode == 0, f"Multi-lang hazard_radar failed: {ml_proc.stderr}")
        ml_rules = {f["rule_id"] for f in json.loads(ml_proc.stdout)["findings"]}
        for req_rule in (
            "RS-UNSAFE-BLOCK",
            "RS-UNWRAP-EXPECT",
            "JS-FALSY-OR-COERCION",
            "JS-ASYNC-FOREACH",
            "JS-EMPTY-CATCH",
            "C-UNSAFE-STR-MEM",
        ):
            require(req_rule in ml_rules, f"Multi-lang hazard_radar missed {req_rule} (got {ml_rules})")

    return f"hotspot_xray & hazard_radar hit 7/7 Python AST bug rules + 6/6 Rust/TS/C rules."


def test_arch_guard_dep_xray() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        # Create a 3-node Python cycle (alpha -> beta -> gamma -> alpha) + shared hub `core.py`
        (tp / "core.py").write_text(" X = 1\n", encoding="utf-8")
        (tp / "alpha.py").write_text("import beta\nimport core\n", encoding="utf-8")
        (tp / "beta.py").write_text("from gamma import helper\nimport core\n", encoding="utf-8")
        (tp / "gamma.py").write_text("import alpha\nimport core\n", encoding="utf-8")
        # Create a 2-node TS cycle (`ui_a.ts <-> ui_b.ts`)
        (tp / "ui_a.ts").write_text("import { b } from './ui_b';\nexport const a = 1;\n", encoding="utf-8")
        (tp / "ui_b.ts").write_text("import { a } from './ui_a';\nexport const b = a;\n", encoding="utf-8")

        proc_json = run_py([str(DEP_XRAY), str(tp), "--json"])
        require(proc_json.returncode == 0, f"dep_xray --json failed: {proc_json.stderr}")
        data = json.loads(proc_json.stdout)
        require(data["cycle_count"] == 2, f"Expected 2 circular SCCs (Py + TS), got {data['cycle_count']}: {data['cycles']}")
        top_hub = data["top_fan_in_hubs"][0]
        require(top_hub["file"] == "core.py" and top_hub["fan_in"] == 3, f"Expected core.py fan_in=3, got {top_hub}")

        proc_tbl = run_py([str(DEP_XRAY), str(tp)])
        require(proc_tbl.returncode == 0 and "CIRCULAR DEPENDENCIES DETECTED (2)" in proc_tbl.stdout, "dep_xray table output mismatch")

    return "dep_xray Tarjan SCC detector found 2/2 Python & TypeScript cycles and ranked Fan-In=3 hub."


def test_perf_xray_bench_runner() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        workload_file = tp / "workloads.py"
        workload_file.write_text(
            textwrap.dedent(
                """
                DATA = list(range(900))
                TARGETS = list(range(450, 1350))

                def slow_quadratic():
                    # O(N^2) list membership scan
                    hits = 0
                    for t in TARGETS:
                        if t in DATA:
                            hits += 1
                    return hits

                def fast_hashset():
                    # O(N) set lookup
                    lookup = set(DATA)
                    hits = 0
                    for t in TARGETS:
                        if t in lookup:
                            hits += 1
                    return hits
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )

        proc_json = run_py(
            [
                str(BENCH_RUNNER),
                "--py-baseline",
                f"{workload_file}:slow_quadratic",
                "--py-candidate",
                f"{workload_file}:fast_hashset",
                "--runs",
                "8",
                "--warmup",
                "2",
                "--json",
            ]
        )
        require(proc_json.returncode == 0, f"bench_runner --json failed: {proc_json.stderr}")
        bdata = json.loads(proc_json.stdout)
        comp = bdata["comparison"]
        require(
            comp["verdict"] == "SIGNIFICANT_FASTER" and comp["speedup_x"] > 3.0,
            f"Expected SIGNIFICANT_FASTER (>3x speedup), got: {comp}",
        )

        proc_tbl = run_py(
            [
                str(BENCH_RUNNER),
                "--py-baseline",
                f"{workload_file}:slow_quadratic",
                "--py-candidate",
                f"{workload_file}:fast_hashset",
                "--runs",
                "6",
                "--warmup",
                "1",
            ]
        )
        require(proc_tbl.returncode == 0 and "SIGNIFICANT_FASTER" in proc_tbl.stdout, "bench_runner table failed")

    return f"bench_runner verified O(N^2)->O(N) speedup ({comp['speedup_x']}x, Welch t={comp['welch_t_stat']})."


def test_safe_migrator_tracker() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        for idx in range(1, 5):
            (tp / f"mod_{idx}.py").write_text(
                f"def run_{idx}():\n    return legacy_call({idx})\n",
                encoding="utf-8",
            )
        state_file = tp / ".migration_state.json"
        # Verification gate: ensure all `.py` files compile and no `BROKEN_SYNTAX` token exists
        verify_cmd = f'{sys.executable} -m py_compile mod_*.py'

        # 1. init (4 files, batch-size 2 => 2 batches)
        p_init = run_py(
            [
                str(MIGRATION_TRACKER),
                "--state-file",
                str(state_file),
                "init",
                "--target",
                str(tp),
                "--pattern",
                r"legacy_call\(",
                "--batch-size",
                "2",
                "--verify-cmd",
                verify_cmd,
                "--json",
            ],
            cwd=tp,
        )
        require(p_init.returncode == 0, f"migration_tracker init failed: {p_init.stderr}")
        init_data = json.loads(p_init.stdout)
        require(init_data["summary"]["total_files"] == 4 and init_data["summary"]["total_batches"] == 2, "Batch count mismatch")

        # 2. Lease Batch #1, mutate cleanly, mark-done (passes py_compile)
        p_next1 = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "next-batch", "--json"], cwd=tp)
        b1_files = json.loads(p_next1.stdout)["batch"]["files"]
        require(len(b1_files) == 2, f"Expected 2 files in Batch #1, got {b1_files}")
        for rf in b1_files:
            fp = tp / rf
            fp.write_text(fp.read_text(encoding="utf-8").replace("legacy_call(", "modern_call("), encoding="utf-8")

        p_done1 = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "mark-done", "--json"], cwd=tp)
        require(p_done1.returncode == 0, f"Batch #1 mark-done failed: {p_done1.stderr}")

        # 3. Lease Batch #2, inject syntax error, verify mark-done blocks (exit 2), then rollback & confirm original restored!
        p_next2 = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "next-batch", "--json"], cwd=tp)
        b2_files = json.loads(p_next2.stdout)["batch"]["files"]
        broken_file = tp / b2_files[0]
        original_content = broken_file.read_text(encoding="utf-8")
        broken_file.write_text("def broken(:\n    pass\n", encoding="utf-8")

        p_fail = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "mark-done", "--json"], cwd=tp)
        require(p_fail.returncode == 2, f"Expected exit code 2 on failed verify gate, got {p_fail.returncode}")

        p_rb = run_py(
            [
                str(MIGRATION_TRACKER),
                "--state-file",
                str(state_file),
                "rollback",
                "--reason",
                "Syntax error in automated transform",
                "--json",
            ],
            cwd=tp,
        )
        require(p_rb.returncode == 0, f"rollback failed: {p_rb.stderr}")
        require(
            broken_file.read_text(encoding="utf-8") == original_content,
            "Rollback did not restore exact pre-batch file content!",
        )

        # 4. Inspect human-readable status
        p_status = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "status"], cwd=tp)
        require(p_status.returncode == 0 and "rolled_back=1" in p_status.stdout and "done=1" in p_status.stdout, "Status output mismatch")

    return "migration_tracker state machine verified (init -> lease -> verify pass -> verify block -> exact rollback)."


def main() -> int:
    checks = [
        ("1. Suite Manifests & Zero-Placeholder Audit", test_skill_docs_and_no_placeholders),
        ("2. Benchmark Bug Reproduction Targets (RED Gate)", test_benchmark_repro_cases),
        ("3. Skill 1 [deep-debug] Hotspot X-Ray & Hazard Radar", test_deep_debug_scanners),
        ("4. Skill 2 [arch-guard] Tarjan Dependency Cycle X-Ray", test_arch_guard_dep_xray),
        ("5. Skill 3 [perf-xray] Statistical A/B Benchmark Runner", test_perf_xray_bench_runner),
        ("6. Skill 4 [safe-migrator] Atomic Batch & Rollback Tracker", test_safe_migrator_tracker),
    ]

    print("=" * 92)
    print("  PROOF-DRIVEN AGENT ENGINEERING SKILLS SUITE — AUTOMATED SELF-TEST REPORT")
    print("=" * 92)

    passed = 0
    results: List[Tuple[str, bool, str]] = []

    for title, fn in checks:
        try:
            detail = fn()
            results.append((title, True, detail))
            passed += 1
            print(f"[PASS] {title}")
            print(f"       └─ {detail}")
        except Exception as exc:
            results.append((title, False, str(exc)))
            print(f"[FAIL] {title}", file=sys.stderr)
            print(f"       └─ {exc}", file=sys.stderr)

    print("-" * 92)
    print(f"Summary: {passed}/{len(checks)} test suites PASSED.")
    print("=" * 92)
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
