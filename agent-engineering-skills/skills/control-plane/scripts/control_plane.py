#!/usr/bin/env python3
"""
Control-Plane Unified Orchestrator (control_plane.py / `agent-cp`)
Zero-dependency master CLI that orchestrates all 7 proof-driven engineering skills
through a single command surface:

  - audit   [target_dir] [--json]          4-engine repo health report (score 0-100)
  - gate    [target_dir] [--staged] [--json]  Pre-commit / PR blocking gate
  - inspect <symbol> [target_dir] [--json] 360° symbol dossier + local hotspot/hazard slice
  - evolve  ...                            Transparent pass-through to `evolve_rule.py`
  - bench   ...                            Transparent pass-through to `bench_runner.py`
  - migrate ...                            Transparent pass-through to `migration_tracker.py`
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SKILLS_DIR = Path(__file__).resolve().parents[2]
HOTSPOT_XRAY = SKILLS_DIR / "deep-debug" / "scripts" / "hotspot_xray.py"
HAZARD_RADAR = SKILLS_DIR / "deep-debug" / "scripts" / "hazard_radar.py"
DEP_XRAY = SKILLS_DIR / "arch-guard" / "scripts" / "dep_xray.py"
SYMBOL_ATLAS = SKILLS_DIR / "symbol-atlas" / "scripts" / "symbol_atlas.py"
DIFF_ATTACK_SURFACE = SKILLS_DIR / "red-team-reviewer" / "scripts" / "diff_attack_surface.py"
EVOLVE_RULE = SKILLS_DIR / "skill-evolver" / "scripts" / "evolve_rule.py"
BENCH_RUNNER = SKILLS_DIR / "perf-xray" / "scripts" / "bench_runner.py"
MIGRATION_TRACKER = SKILLS_DIR / "safe-migrator" / "scripts" / "migration_tracker.py"


def run_json_tool(script: Path, args: List[str], timeout: int = 45) -> Tuple[int, Dict[str, Any], str]:
    proc = subprocess.run(
        [sys.executable, str(script)] + args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    data: Dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            data = {"raw_stdout": proc.stdout.strip()[:1000]}
    return proc.returncode, data, proc.stderr.strip()


def compute_health_score(cycles: int, high_hazards: int, med_hazards: int, max_risk: float) -> int:
    score = 100.0
    score -= cycles * 18.0
    score -= high_hazards * 6.5
    score -= min(20.0, med_hazards * 1.5)
    if max_risk >= 35.0:
        score -= min(10.0, (max_risk - 35.0) * 0.3)
    return max(0, min(100, int(round(score))))


def cmd_audit(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="agent-cp audit", description="Full 4-engine repository health audit.")
    parser.add_argument("target_dir", nargs="?", default=".", help="Target directory or file (default: .)")
    parser.add_argument("--db", default="/tmp/.agent-atlas.db", help="Symbol-Atlas SQLite DB path.")
    parser.add_argument("--top", type=int, default=5, help="Top hotspots to show (default: 5).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report.")
    args = parser.parse_args(argv)

    target = str(Path(args.target_dir).resolve())

    rc_atlas, atlas_data, atlas_err = run_json_tool(SYMBOL_ATLAS, ["index", target, "--db", args.db, "--json"])
    rc_hot, hot_data, hot_err = run_json_tool(HOTSPOT_XRAY, [target, "--top", str(args.top), "--json"])
    rc_haz, haz_data, haz_err = run_json_tool(HAZARD_RADAR, [target, "--limit", "100", "--json"])
    rc_dep, dep_data, dep_err = run_json_tool(DEP_XRAY, [target, "--top", "5", "--json"])

    if any(rc != 0 for rc in (rc_atlas, rc_hot, rc_haz, rc_dep)):
        err_report = {
            "error": "One or more audit engines failed.",
            "atlas_err": atlas_err,
            "hotspot_err": hot_err,
            "hazard_err": haz_err,
            "dep_err": dep_err,
        }
        if args.json:
            print(json.dumps(err_report, indent=2, ensure_ascii=False))
        else:
            print(f"[agent-cp audit] ERROR: {err_report}", file=sys.stderr)
        return 1

    findings = haz_data.get("findings", [])
    high_count = sum(1 for f in findings if f.get("severity") == "HIGH")
    med_count = sum(1 for f in findings if f.get("severity") == "MED")
    cycle_count = int(dep_data.get("cycle_count", 0))
    hotspots = hot_data.get("hotspots", [])
    max_risk = max((float(h.get("risk_score", 0.0)) for h in hotspots), default=0.0)
    health_score = compute_health_score(cycle_count, high_count, med_count, max_risk)

    # Top 3 risky files by weighted hazard + hotspot risk
    file_scores: Dict[str, float] = {}
    for h in hotspots:
        f = str(h.get("file", ""))
        file_scores[f] = file_scores.get(f, 0.0) + float(h.get("risk_score", 0.0))
    for fnd in findings:
        f = str(fnd.get("file", ""))
        file_scores[f] = file_scores.get(f, 0.0) + (15.0 if fnd.get("severity") == "HIGH" else 5.0)
    top_files = sorted(file_scores.items(), key=lambda kv: -kv[1])[:3]

    next_cmds: List[str] = []
    if cycle_count > 0:
        next_cmds.append(f"python3 {DEP_XRAY} {args.target_dir}  # Untangle {cycle_count} circular dependency SCC(s)")
    if top_files:
        next_cmds.append(f"agent-cp gate {args.target_dir}  # Inspect PR blocking hazards")
        next_cmds.append(f"python3 {HAZARD_RADAR} {top_files[0][0]}  # Deep dive top risky file")

    report = {
        "target": target,
        "health_score": health_score,
        "summary": {
            "indexed_files": atlas_data.get("total_indexed_files", 0),
            "symbols": atlas_data.get("total_symbols", 0),
            "edges": atlas_data.get("total_edges", 0),
            "cycle_count": cycle_count,
            "high_hazards": high_count,
            "med_hazards": med_count,
            "total_hazards": len(findings),
            "max_hotspot_risk": max_risk,
        },
        "top_risky_files": [{"file": f, "combined_risk": round(s, 2)} for f, s in top_files],
        "top_hotspots": hotspots[: args.top],
        "cycles": dep_data.get("cycles", []),
        "high_findings": [f for f in findings if f.get("severity") == "HIGH"][:10],
        "recommended_actions": next_cmds,
    }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    print("=" * 92)
    print(f"  CONTROL PLANE v2.0 — GLOBAL HEALTH AUDIT REPORT | SCORE: {health_score}/100")
    print("=" * 92)
    print(f"Target       : {target}")
    print(
        f"Symbol Atlas : {report['summary']['indexed_files']} files | "
        f"{report['summary']['symbols']} symbols | {report['summary']['edges']} edges"
    )
    print(
        f"Architecture : {cycle_count} circular SCC(s) | "
        f"Hazards: HIGH={high_count}, MED={med_count} (total={len(findings)})"
    )
    if top_files:
        print("-" * 92)
        print("Top 3 High-Risk Files:")
        for idx, (fname, fscore) in enumerate(top_files, start=1):
            print(f"  #{idx} Risk={fscore:6.2f}  {fname}")
    if next_cmds:
        print("-" * 92)
        print("Recommended Next Commands:")
        for cmd in next_cmds:
            print(f"  $ {cmd}")
    print("=" * 92)
    return 0


def cmd_gate(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="agent-cp gate", description="Pre-commit / PR automated blocking gate.")
    parser.add_argument("target_dir", nargs="?", default=".", help="Target directory or file (default: .)")
    parser.add_argument("--staged", action="store_true", help="Inspect staged diff for attack surface.")
    parser.add_argument("--base", default=None, help="Git base ref for diff attack surface.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    target = str(Path(args.target_dir).resolve())

    rc_dep, dep_data, _ = run_json_tool(DEP_XRAY, [target, "--json"])
    rc_haz, haz_data, _ = run_json_tool(HAZARD_RADAR, [target, "--limit", "100", "--json"])

    diff_args = ["--json"]
    if args.staged:
        diff_args.append("--staged")
    elif args.base:
        diff_args.extend(["--base", args.base])
    rc_diff, diff_data, _ = run_json_tool(DIFF_ATTACK_SURFACE, diff_args)

    cycle_count = int(dep_data.get("cycle_count", 0)) if rc_dep == 0 else -1
    high_hazards = [
        f for f in haz_data.get("findings", []) if f.get("severity") == "HIGH"
    ] if rc_haz == 0 else []

    blocked = (cycle_count > 0) or (len(high_hazards) > 0) or (rc_dep != 0) or (rc_haz != 0)
    verdict = "GATE_BLOCKED" if blocked else "GATE_PASSED"

    report = {
        "verdict": verdict,
        "target": target,
        "cycle_count": cycle_count,
        "cycles": dep_data.get("cycles", []),
        "high_hazard_count": len(high_hazards),
        "high_hazards": high_hazards[:20],
        "diff_attack_surface": diff_data if rc_diff == 0 else {"surfaces": [], "summary": {}},
    }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if blocked else 0

    print("=" * 92)
    print(f"  CONTROL PLANE v2.0 — PRE-COMMIT / PR GATE: {verdict}")
    print("=" * 92)
    print(f"Circular Dependencies : {cycle_count}")
    print(f"HIGH-Severity Hazards : {len(high_hazards)}")
    surf_sum = report["diff_attack_surface"].get("summary", {})
    print(
        f"Diff Attack Surface   : {surf_sum.get('hunks', 0)} hunks | "
        f"{surf_sum.get('async_yields', 0)} async yields | "
        f"{surf_sum.get('state_mutations', 0)} state writes"
    )
    if cycle_count > 0:
        print("\n[BLOCK] Circular Dependencies:")
        for c in report["cycles"]:
            print(f"  - {' -> '.join(c.get('cycle_path', []))}")
    if high_hazards:
        print("\n[BLOCK] HIGH Hazards:")
        for h in high_hazards[:10]:
            print(f"  - [{h['rule_id']}] {h['file']}:{h['line']} — {h['title']}")
    print("=" * 92)
    return 1 if blocked else 0


def cmd_inspect(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="agent-cp inspect", description="360° single-symbol inspection dossier.")
    parser.add_argument("symbol", help="Symbol or function name to inspect.")
    parser.add_argument("target_dir", nargs="?", default=".", help="Target directory to index/search (default: .)")
    parser.add_argument("--db", default="/tmp/.agent-atlas.db", help="Symbol-Atlas SQLite DB path.")
    parser.add_argument("--depth", type=int, default=3, help="Call-tree depth (default: 3).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    target_path = Path(args.target_dir).resolve()
    run_json_tool(SYMBOL_ATLAS, ["index", str(target_path), "--db", args.db, "--json"])
    rc_q, q_data, q_err = run_json_tool(
        SYMBOL_ATLAS,
        ["query", args.symbol, "--db", args.db, "--depth", str(args.depth), "--json"],
    )
    if rc_q != 0:
        if args.json:
            print(json.dumps({"error": q_err}, indent=2))
        else:
            print(f"[agent-cp inspect] ERROR: {q_err}", file=sys.stderr)
        return 1

    def_files: List[str] = []
    for d in q_data.get("definitions", []):
        rel_f = str(d.get("file", ""))
        cand = (target_path / rel_f) if target_path.is_dir() else target_path
        if cand.exists() and str(cand) not in def_files:
            def_files.append(str(cand))

    local_hotspots: List[Dict[str, Any]] = []
    local_hazards: List[Dict[str, Any]] = []
    for df in def_files[:3]:
        rc_h, h_data, _ = run_json_tool(HOTSPOT_XRAY, [df, "--top", "5", "--json"])
        if rc_h == 0:
            local_hotspots.extend(h_data.get("hotspots", []))
        rc_r, r_data, _ = run_json_tool(HAZARD_RADAR, [df, "--limit", "20", "--json"])
        if rc_r == 0:
            local_hazards.extend(r_data.get("findings", []))

    dossier = {
        "symbol": args.symbol,
        "target": str(target_path),
        "atlas": q_data,
        "local_hotspots": local_hotspots,
        "local_hazards": local_hazards,
    }
    if args.json:
        print(json.dumps(dossier, indent=2, ensure_ascii=False))
        return 0

    print("=" * 92)
    print(f"  CONTROL PLANE v2.0 — 360° SYMBOL DOSSIER: `{args.symbol}`")
    print("=" * 92)
    defs = q_data.get("definitions", [])
    if defs:
        print("Definitions:")
        for d in defs:
            print(f"  - [{d['kind']}] {d['qualified_name']} @ {d['file']}:{d['line']}-{d['end_line']}")
    else:
        print("Definitions: (no exact match found)")
    print(
        f"Call Graph  : {len(q_data.get('callers', []))} direct caller(s) | "
        f"{len(q_data.get('callees', []))} direct callee(s) | "
        f"{len(q_data.get('state_mutated_by_symbol', []))} state mutation(s)"
    )
    if local_hazards:
        print(f"Local File Hazards ({len(local_hazards)}):")
        for fnd in local_hazards[:8]:
            print(f"  - [{fnd['severity']}] L{fnd['line']} [{fnd['rule_id']}] {fnd['title']}")
    print("=" * 92)
    return 0


def passthrough(script: Path, argv: List[str]) -> int:
    proc = subprocess.run([sys.executable, str(script)] + argv, check=False)
    return proc.returncode


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(
            "Usage: agent-cp <audit|gate|inspect|evolve|bench|migrate> [options]\n\n"
            "Unified Orchestrator Commands:\n"
            "  audit   [dir] [--json]            Run atlas + hotspot + hazard + dep_xray health audit (0-100)\n"
            "  gate    [dir] [--staged] [--json] Run zero-cycle + zero-HIGH-hazard + diff attack surface gate\n"
            "  inspect <sym> [dir] [--json]      360° symbol dossier + local file hotspots & hazards\n\n"
            "Pass-Through Commands:\n"
            "  evolve  ...                       Forward to skill-evolver/scripts/evolve_rule.py\n"
            "  bench   ...                       Forward to perf-xray/scripts/bench_runner.py\n"
            "  migrate ...                       Forward to safe-migrator/scripts/migration_tracker.py"
        )
        return 0

    sub = args[0]
    rest = args[1:]
    if sub == "audit":
        return cmd_audit(rest)
    if sub == "gate":
        return cmd_gate(rest)
    if sub == "inspect":
        return cmd_inspect(rest)
    if sub == "evolve":
        return passthrough(EVOLVE_RULE, rest)
    if sub == "bench":
        return passthrough(BENCH_RUNNER, rest)
    if sub == "migrate":
        return passthrough(MIGRATION_TRACKER, rest)

    print(f"[agent-cp] ERROR: Unknown subcommand `{sub}`. Run `agent-cp --help`.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
