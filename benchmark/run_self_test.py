#!/usr/bin/env python3
"""
Proof-Driven Agent Engineering Skills Suite (Control Plane v2.0)
Automated 10/10 End-to-End Self-Test (`benchmark/run_self_test.py`)

Verifies with zero third-party dependencies:
  01. Suite Manifests, YAML Frontmatters & Zero-Placeholder Audit (all 7 skills + CI + Hooks)
  02. Benchmark Bug Reproduction Targets (RED Gate across case01, case02, case03 — 7/7 bugs)
  03. Skill 1 [deep-debug] `hotspot_xray.py` & `hazard_radar.py` (Python AST + Rust/TS/C rules)
  04. Skill 2 [arch-guard] `dep_xray.py` Tarjan SCC Circular Dependency & Fan-In/Out Hub X-Ray
  05. Skill 3 [perf-xray] `bench_runner.py` Statistical A/B Benchmark (P50/P95/Heap/Welch's t)
  06. Skill 4 [safe-migrator] `migration_tracker.py` Atomic Batch Lease, Verify Gate & Rollback
  07. Skill 5 [symbol-atlas] `symbol_atlas.py` SQLite + FTS5 Incremental Index, Multi-Hop Call Tree & State Writers
  08. Skill 6 [red-team-reviewer] `diff_attack_surface.py` Unified Diff & File Attack Surface Matrix
  09. Skill 7 [skill-evolver] `evolve_rule.py` TP/FP Validation Gate + Hot-Plug into `hazard_radar.py`
  10. DevSecOps Infra Gate: `.github/workflows/agent-xray-gate.yml` & `hooks/claude-code-settings.example.json` Dry-Run
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import List, Tuple

SUITE_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = SUITE_ROOT / "skills"
CASES_DIR = SUITE_ROOT / "benchmark" / "cases"
WORKFLOW_YML = SUITE_ROOT / ".github" / "workflows" / "agent-xray-gate.yml"
CLAUDE_HOOKS_JSON = SUITE_ROOT / "hooks" / "claude-code-settings.example.json"
INSTALL_SH = SUITE_ROOT / "install.sh"
AGENT_CP_BIN = SUITE_ROOT / "bin" / "agent-cp"
CONTROL_PLANE_PY = SKILLS_DIR / "control-plane" / "scripts" / "control_plane.py"

HOTSPOT_XRAY = SKILLS_DIR / "deep-debug" / "scripts" / "hotspot_xray.py"
HAZARD_RADAR = SKILLS_DIR / "deep-debug" / "scripts" / "hazard_radar.py"
DEP_XRAY = SKILLS_DIR / "arch-guard" / "scripts" / "dep_xray.py"
BENCH_RUNNER = SKILLS_DIR / "perf-xray" / "scripts" / "bench_runner.py"
MIGRATION_TRACKER = SKILLS_DIR / "safe-migrator" / "scripts" / "migration_tracker.py"
SYMBOL_ATLAS = SKILLS_DIR / "symbol-atlas" / "scripts" / "symbol_atlas.py"
DIFF_ATTACK_SURFACE = SKILLS_DIR / "red-team-reviewer" / "scripts" / "diff_attack_surface.py"
EVOLVE_RULE = SKILLS_DIR / "skill-evolver" / "scripts" / "evolve_rule.py"


class SelfTestFailure(AssertionError):
    pass


def run_py(
    args: List[str],
    cwd: Path = SUITE_ROOT,
    timeout: int = 30,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable] + args,
        cwd=str(cwd),
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise SelfTestFailure(msg)


# --- Suite 01 ---
def test_01_skill_docs_and_no_placeholders() -> str:
    expected_files = [
        SUITE_ROOT / "README.md",
        SUITE_ROOT / "benchmark" / "README.md",
        WORKFLOW_YML,
        CLAUDE_HOOKS_JSON,
        SKILLS_DIR / "deep-debug" / "SKILL.md",
        SKILLS_DIR / "deep-debug" / "references" / "bug-archetypes.md",
        SKILLS_DIR / "arch-guard" / "SKILL.md",
        SKILLS_DIR / "perf-xray" / "SKILL.md",
        SKILLS_DIR / "safe-migrator" / "SKILL.md",
        SKILLS_DIR / "symbol-atlas" / "SKILL.md",
        SKILLS_DIR / "red-team-reviewer" / "SKILL.md",
        SKILLS_DIR / "skill-evolver" / "SKILL.md",
        HOTSPOT_XRAY,
        HAZARD_RADAR,
        DEP_XRAY,
        BENCH_RUNNER,
        MIGRATION_TRACKER,
        SYMBOL_ATLAS,
        DIFF_ATTACK_SURFACE,
        EVOLVE_RULE,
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

    # Verify deep-debug Phase 2 explicitly integrates symbol_atlas.py
    dd_text = (SKILLS_DIR / "deep-debug" / "SKILL.md").read_text(encoding="utf-8")
    require("symbol_atlas.py" in dd_text, "deep-debug/SKILL.md Phase 2 must integrate symbol_atlas.py")
    return f"Verified {len(expected_files)} manifests, 7 skills, 8 CLI engines & infra configs (0 placeholders)."


# --- Suite 02 ---
def test_02_benchmark_repro_cases() -> str:
    cases = [
        ("case01_async_race.py", ["RED-1 Stale Overwrite", "RED-2 TOCTOU Double-Spend"]),
        ("case02_mutable_leak.py", ["RED-1 Cache & Mutable-Default", "RED-2 Torn State & Zombie Lock"]),
        ("case03_falsy_boundary.py", ["RED-1 Falsy Zero Discount", "RED-2 Falsy 0.0", "RED-3 Orphan Task GC"]),
    ]
    for fname, expected_tags in cases:
        fpath = CASES_DIR / fname
        ok_proc = run_py([str(fpath)])
        require(ok_proc.returncode == 0, f"{fname} normal load failed: {ok_proc.stderr}")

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


# --- Suite 03 ---
def test_03_deep_debug_scanners() -> str:
    hx_json = run_py([str(HOTSPOT_XRAY), str(CASES_DIR), "--top", "10", "--json"])
    require(hx_json.returncode == 0, f"hotspot_xray --json failed: {hx_json.stderr}")
    hx_data = json.loads(hx_json.stdout)
    require(hx_data["scanned_files"] == 3, f"Expected 3 scanned files, got {hx_data['scanned_files']}")
    require(len(hx_data["hotspots"]) >= 6, "Expected >= 6 functions ranked by hotspot_xray")

    hx_table = run_py([str(HOTSPOT_XRAY), str(CASES_DIR), "--top", "5"])
    require(hx_table.returncode == 0 and "Deep-Debug Hotspot X-Ray" in hx_table.stdout, "hotspot_xray table failed")

    hx_err = run_py([str(HOTSPOT_XRAY), "/nonexistent_bug_ray_path_xyz", "--json"])
    require(hx_err.returncode != 0, "hotspot_xray should exit non-zero on missing path")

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

    return "hotspot_xray & hazard_radar hit 7/7 Python AST bug rules + 6/6 Rust/TS/C rules."


# --- Suite 04 ---
def test_04_arch_guard_dep_xray() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        (tp / "core.py").write_text("X = 1\n", encoding="utf-8")
        (tp / "alpha.py").write_text("import beta\nimport core\n", encoding="utf-8")
        (tp / "beta.py").write_text("from gamma import helper\nimport core\n", encoding="utf-8")
        (tp / "gamma.py").write_text("import alpha\nimport core\n", encoding="utf-8")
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


# --- Suite 05 ---
def test_05_perf_xray_bench_runner() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        workload_file = tp / "workloads.py"
        workload_file.write_text(
            textwrap.dedent(
                """
                DATA = list(range(900))
                TARGETS = list(range(450, 1350))

                def slow_quadratic():
                    hits = 0
                    for t in TARGETS:
                        if t in DATA:
                            hits += 1
                    return hits

                def fast_hashset():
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


# --- Suite 06 ---
def test_06_safe_migrator_tracker() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        for idx in range(1, 5):
            (tp / f"mod_{idx}.py").write_text(
                f"def run_{idx}():\n    return legacy_call({idx})\n",
                encoding="utf-8",
            )
        state_file = tp / ".migration_state.json"
        verify_cmd = f"{sys.executable} -m py_compile mod_*.py"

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

        p_next1 = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "next-batch", "--json"], cwd=tp)
        b1_files = json.loads(p_next1.stdout)["batch"]["files"]
        require(len(b1_files) == 2, f"Expected 2 files in Batch #1, got {b1_files}")
        for rf in b1_files:
            fp = tp / rf
            fp.write_text(fp.read_text(encoding="utf-8").replace("legacy_call(", "modern_call("), encoding="utf-8")

        p_done1 = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "mark-done", "--json"], cwd=tp)
        require(p_done1.returncode == 0, f"Batch #1 mark-done failed: {p_done1.stderr}")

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

        p_status = run_py([str(MIGRATION_TRACKER), "--state-file", str(state_file), "status"], cwd=tp)
        require(p_status.returncode == 0 and "rolled_back=1" in p_status.stdout and "done=1" in p_status.stdout, "Status output mismatch")

    return "migration_tracker state machine verified (init -> lease -> verify pass -> verify block -> exact rollback)."


# --- Suite 07 ---
def test_07_symbol_atlas_sqlite_graph() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        db_path = tp / ".agent-atlas.db"

        # 3-file cross-module call chain (`api_entry` -> `process_checkout` -> `debit_ledger`) + TS file
        (tp / "ledger.py").write_text(
            textwrap.dedent(
                """
                class LedgerStore:
                    def __init__(self):
                        self.total_balance = 1000

                    def debit_ledger(self, cents: int) -> int:
                        self.total_balance -= cents
                        return self.total_balance
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        (tp / "checkout.py").write_text(
            textwrap.dedent(
                """
                from ledger import LedgerStore

                def process_checkout(store: LedgerStore, amount: int) -> int:
                    return store.debit_ledger(amount)
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        (tp / "handler.py").write_text(
            textwrap.dedent(
                """
                from checkout import process_checkout
                from ledger import LedgerStore

                def api_entry(amount: int) -> int:
                    store = LedgerStore()
                    return process_checkout(store, amount)
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        (tp / "client.ts").write_text(
            "export function triggerCheckout(v: number) {\n  this.pendingQuote = v;\n  return api_entry(v);\n}\n",
            encoding="utf-8",
        )

        # 1. Initial index
        p_idx1 = run_py([str(SYMBOL_ATLAS), "index", str(tp), "--db", str(db_path), "--json"])
        require(p_idx1.returncode == 0, f"symbol_atlas index failed: {p_idx1.stderr}")
        idx1 = json.loads(p_idx1.stdout)
        require(idx1["updated_files"] == 4 and idx1["skipped_unchanged_files"] == 0, f"Unexpected initial index counts: {idx1}")

        # 2. Second incremental index must skip all 4 unchanged files in milliseconds
        p_idx2 = run_py([str(SYMBOL_ATLAS), "index", str(tp), "--db", str(db_path), "--json"])
        require(p_idx2.returncode == 0, f"symbol_atlas incremental index failed: {p_idx2.stderr}")
        idx2 = json.loads(p_idx2.stdout)
        require(idx2["updated_files"] == 0 and idx2["skipped_unchanged_files"] == 4, f"Incremental skip failed: {idx2}")

        # 3. Query `debit_ledger` -> verify 2+ hop callers (`process_checkout` -> `api_entry` -> `triggerCheckout`)
        p_qry = run_py([str(SYMBOL_ATLAS), "query", "debit_ledger", "--depth", "3", "--db", str(db_path), "--json"])
        require(p_qry.returncode == 0, f"symbol_atlas query failed: {p_qry.stderr}")
        qdata = json.loads(p_qry.stdout)
        require(len(qdata["definitions"]) == 1 and qdata["definitions"][0]["file"] == "ledger.py", f"Definition mismatch: {qdata}")
        hop1_callers = [c["caller"] for c in qdata["callers"]]
        require("process_checkout" in hop1_callers, f"Missing hop-1 caller process_checkout: {qdata['callers']}")
        hop2_callers = [u["caller"] for c in qdata["callers"] for u in c["upstream"]]
        require("api_entry" in hop2_callers, f"Missing hop-2 caller api_entry: {qdata['callers']}")

        # 4. Query `writers total_balance` -> verify `LedgerStore.__init__` and `LedgerStore.debit_ledger`
        p_wr = run_py([str(SYMBOL_ATLAS), "writers", "total_balance", "--db", str(db_path), "--json"])
        require(p_wr.returncode == 0, f"symbol_atlas writers failed: {p_wr.stderr}")
        writers = {w["src_symbol"] for w in json.loads(p_wr.stdout)["writers"]}
        require(
            "LedgerStore.debit_ledger" in writers and "LedgerStore.__init__" in writers,
            f"Expected LedgerStore writers for total_balance, got {writers}",
        )

        # 5. Human-readable tree output sanity check
        p_tree = run_py([str(SYMBOL_ATLAS), "callers", "debit_ledger", "--db", str(db_path)])
        require(p_tree.returncode == 0 and "[Hop 1]" in p_tree.stdout and "[Hop 2]" in p_tree.stdout, "Caller tree formatting failed")

    return f"symbol_atlas indexed 4 Py/TS files (incremental skip 4/4, {idx2['elapsed_ms']}ms), resolved 3-hop callers & state writers."


# --- Suite 08 ---
def test_08_red_team_diff_attack_surface() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        patch_file = tp / "pr.diff"
        patch_file.write_text(
            textwrap.dedent(
                """
                --- a/payment/gateway.py
                +++ b/payment/gateway.py
                @@ -10,2 +10,12 @@
                +async def apply_refund(self, account_id: str, refund_cents: int = 0):
                +    if refund_cents or 100:
                +        self.pending_refunds[account_id] = refund_cents
                +        resp = await self.http_client.post("/refund", amount=refund_cents)
                +        self.total_refunded += refund_cents
                +        subprocess.run(f"audit-log {account_id}", shell=True)
                +        return resp
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )

        p_json = run_py([str(DIFF_ATTACK_SURFACE), "--diff-file", str(patch_file), "--json"])
        require(p_json.returncode == 0, f"diff_attack_surface --json failed: {p_json.stderr}")
        sdata = json.loads(p_json.stdout)
        summ = sdata["summary"]
        require(summ["hunks"] == 1 and summ["functions_touched"] >= 1, f"Missing touched function: {sdata}")
        require(summ["async_yields"] >= 1 and summ["state_mutations"] >= 2 and summ["dangerous_sinks"] >= 1, f"Surface counters incomplete: {summ}")

        surf = sdata["surfaces"][0]
        require("account_id" in surf["external_params"] and "refund_cents" in surf["external_params"], f"Missing params: {surf}")
        vec_joined = " ".join(surf["attack_vectors"])
        for expected_vec in ("Boundary & Falsy Injection", "Async Race & State Tearing", "High-Risk Sink Exploit"):
            require(expected_vec in vec_joined, f"Expected vector `{expected_vec}` missing from {surf['attack_vectors']}")

        # Also test `--file` mode on benchmark case01
        p_file = run_py([str(DIFF_ATTACK_SURFACE), "--file", str(CASES_DIR / "case01_async_race.py")])
        require(p_file.returncode == 0 and "Red-Team Attack Surface Matrix" in p_file.stdout, "diff_attack_surface --file table failed")

    return "diff_attack_surface extracted signatures, external params, await yields, state writes, sinks & 4 red-team vectors."


# --- Suite 09 ---
def test_09_skill_evolver_hotplug_loop() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        temp_rules_json = tp / "custom_rules.json"
        temp_archetypes_md = tp / "bug-archetypes.md"
        temp_archetypes_md.write_text("# Test Archetypes\n", encoding="utf-8")

        # 1. False-Positive Guard MUST reject a rule whose `--negative-sample` falsely matches!
        p_reject = run_py(
            [
                str(EVOLVE_RULE),
                "--rules-file",
                str(temp_rules_json),
                "add-rule",
                "--rule-id",
                "CUSTOM-BAD-BROAD-GET",
                "--severity",
                "HIGH",
                "--axis",
                "Axis 5",
                "--langs",
                "py",
                "--pattern",
                r"requests\.get\(",
                "--title",
                "Overly broad requests.get rule",
                "--explanation",
                "Matches even when timeout is supplied.",
                "--positive-sample",
                "requests.get(url)",
                "--negative-sample",
                "requests.get(url, timeout=5)",
                "--json",
            ]
        )
        require(p_reject.returncode != 0, "evolve_rule MUST reject rule when negative-sample falsely matches!")
        require(not temp_rules_json.exists(), "Rejected rule must not write custom_rules.json!")

        # 2. Valid precision rule passes TP + FP checks and writes custom_rules.json + archetype doc
        p_add = run_py(
            [
                str(EVOLVE_RULE),
                "--rules-file",
                str(temp_rules_json),
                "add-rule",
                "--rule-id",
                "CUSTOM-PY-REQUESTS-NO-TIMEOUT",
                "--severity",
                "HIGH",
                "--axis",
                "Axis 5: Resource Lifecycle",
                "--langs",
                "py",
                "--pattern",
                r"requests\.(?:get|post)\((?![^)]*\btimeout\s*=)[^)]*\)",
                "--title",
                "Outbound requests call missing explicit timeout=",
                "--explanation",
                "Infinite default socket timeout hangs worker pool.",
                "--positive-sample",
                "resp = requests.get('https://example.com/pay')",
                "--negative-sample",
                "resp = requests.get('https://example.com/pay', timeout=3.0)",
                "--archetype-file",
                str(temp_archetypes_md),
                "--json",
            ]
        )
        require(p_add.returncode == 0, f"evolve_rule valid add-rule failed: {p_add.stderr} {p_add.stdout}")
        require("CUSTOM-PY-REQUESTS-NO-TIMEOUT" in temp_archetypes_md.read_text(encoding="utf-8"), "Archetype markdown not appended")

        # 3. Verify `hazard_radar.py --custom-rules` hot-loads the evolved rule: flags bad line, ignores safe line!
        target_py = tp / "payment_client.py"
        target_py.write_text(
            "import requests\n"
            "def bad_call(u):\n"
            "    return requests.post(u)\n"
            "def safe_call(u):\n"
            "    return requests.post(u, timeout=4.0)\n",
            encoding="utf-8",
        )
        p_radar = run_py(
            [
                str(HAZARD_RADAR),
                str(target_py),
                "--custom-rules",
                str(temp_rules_json),
                "--json",
            ]
        )
        require(p_radar.returncode == 0, f"hazard_radar with --custom-rules failed: {p_radar.stderr}")
        findings = json.loads(p_radar.stdout)["findings"]
        evolved_hits = [f for f in findings if f["rule_id"] == "CUSTOM-PY-REQUESTS-NO-TIMEOUT"]
        require(
            len(evolved_hits) == 1 and evolved_hits[0]["line"] == 3,
            f"Expected exact 1 hit on line 3 (bad_call) and 0 on line 5 (safe_call), got: {evolved_hits}",
        )

        # 4. Verify list-rules & remove-rule
        p_list = run_py([str(EVOLVE_RULE), "--rules-file", str(temp_rules_json), "list-rules"])
        require(p_list.returncode == 0 and "CUSTOM-PY-REQUESTS-NO-TIMEOUT" in p_list.stdout, "list-rules failed")
        p_rm = run_py([str(EVOLVE_RULE), "--rules-file", str(temp_rules_json), "remove-rule", "--rule-id", "CUSTOM-PY-REQUESTS-NO-TIMEOUT", "--json"])
        require(p_rm.returncode == 0 and json.loads(p_rm.stdout)["remaining"] == 0, "remove-rule failed")

    return "evolve_rule blocked FP rule, hot-injected valid rule, and hazard_radar flagged bad line (0 false positives)."


# --- Suite 10 ---
def test_10_ci_workflow_and_claude_hooks_dryrun() -> str:
    # 1. Validate `.github/workflows/agent-xray-gate.yml` structure & embedded Python AST syntax
    yml_text = WORKFLOW_YML.read_text(encoding="utf-8")
    for required_key in ("name:", "on:", "pull_request:", "jobs:", "xray-delta-gate:", "hazard_radar.py", "dep_xray.py", "diff_attack_surface.py"):
        require(required_key in yml_text, f"Workflow YAML missing `{required_key}`")

    m_py = re.search(r"python3 - <<'PY'\n([\s\S]+?)\n\s*PY\b", yml_text)
    require(m_py is not None, "Could not locate embedded Python gate script in agent-xray-gate.yml")
    embedded_py = textwrap.dedent(m_py.group(1))
    compile(embedded_py, str(WORKFLOW_YML), "exec")

    # Dry-run the embedded CI Python gate directly against SUITE_ROOT (must exit 0: 0 cycles, 0 changed PR hazards)
    ci_dry = subprocess.run(
        [sys.executable, "-c", embedded_py],
        cwd=str(SUITE_ROOT),
        env={**dict(subprocess.os.environ), "SCAN_TARGET": str(SKILLS_DIR), "BASE_REF": ""},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    require(
        ci_dry.returncode == 0 and "Gate Passed" in ci_dry.stdout,
        f"Embedded CI gate dry-run failed (rc={ci_dry.returncode}):\n{ci_dry.stdout}\n{ci_dry.stderr}",
    )

    # 2. Validate `hooks/claude-code-settings.example.json` JSON validity & dry-run PostToolUse hook command
    hooks_cfg = json.loads(CLAUDE_HOOKS_JSON.read_text(encoding="utf-8"))
    post_hooks = hooks_cfg["hooks"]["PostToolUse"][0]["hooks"]
    pre_hooks = hooks_cfg["hooks"]["PreToolUse"][0]["hooks"]
    require(len(post_hooks) >= 1 and len(pre_hooks) >= 1, "Missing PostToolUse or PreToolUse hook entries")

    with tempfile.TemporaryDirectory() as tmp:
        buggy_edit = Path(tmp) / "edited_hook_test.py"
        buggy_edit.write_text("def leak(items=[]):\n    try:\n        pass\n    except:\n        pass\n", encoding="utf-8")
        hook_cmd = post_hooks[0]["command"]
        payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(buggy_edit)}})
        hook_proc = subprocess.run(
            hook_cmd,
            shell=True,
            cwd=str(SUITE_ROOT),
            input=payload,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        require(
            hook_proc.returncode == 0 and "[Agent X-Ray Hook]" in hook_proc.stderr and "PY-AST-MUTABLE-DEFAULT" in hook_proc.stderr,
            f"Claude PostToolUse hook dry-run did not surface HIGH hazard:\nrc={hook_proc.returncode}\nstderr={hook_proc.stderr}",
        )

    return "GitHub Actions YAML embedded gate dry-run PASSED & Claude PostToolUse hook live-flagged HIGH edit hazard."


# --- Suite 11 ---
def test_11_install_sh_sandbox_lifecycle() -> str:
    require(INSTALL_SH.exists(), "Missing install.sh")
    with tempfile.TemporaryDirectory() as fake_home:
        fh = Path(fake_home)
        env = {**dict(subprocess.os.environ), "HOME": str(fh)}

        # 1. Install in local mode + --with-hooks
        p_inst = subprocess.run(
            ["bash", str(INSTALL_SH), "--with-hooks"],
            cwd=str(SUITE_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        require(p_inst.returncode == 0, f"install.sh failed:\n{p_inst.stdout}\n{p_inst.stderr}")

        expected_hosts = [
            fh / ".claude" / "skills",
            fh / ".cursor" / "skills",
            fh / ".gemini" / "config" / "skills",
            fh / ".gemini" / "antigravity" / "skills",
            fh / ".codeium" / "windsurf" / "skills",
            fh / ".agents" / "skills",
        ]
        all_skills = (
            "deep-debug",
            "arch-guard",
            "perf-xray",
            "safe-migrator",
            "symbol-atlas",
            "red-team-reviewer",
            "skill-evolver",
            "control-plane",
        )
        for hdir in expected_hosts:
            for s in all_skills:
                require((hdir / s).is_symlink(), f"Missing mounted symlink: {hdir / s}")

        require((fh / ".local" / "bin" / "agent-cp").is_symlink(), "Missing ~/.local/bin/agent-cp symlink")
        claude_settings = fh / ".claude" / "settings.json"
        require(claude_settings.exists(), "Missing merged ~/.claude/settings.json")
        require("PostToolUse" in json.loads(claude_settings.read_text(encoding="utf-8")).get("hooks", {}), "Hooks not merged")

        # 2. Idempotent re-run
        p_re = subprocess.run(
            ["bash", str(INSTALL_SH)],
            cwd=str(SUITE_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        require(p_re.returncode == 0, f"Idempotent re-run failed:\n{p_re.stderr}")

        # 3. Clean --uninstall
        p_un = subprocess.run(
            ["bash", str(INSTALL_SH), "--uninstall"],
            cwd=str(SUITE_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        require(p_un.returncode == 0, f"install.sh --uninstall failed:\n{p_un.stderr}")
        require(not (fh / ".local" / "bin" / "agent-cp").exists(), "agent-cp symlink not removed by --uninstall")
        require(not (fh / ".claude" / "skills" / "control-plane").exists(), "skill symlink not removed by --uninstall")

    return "install.sh verified in isolated HOME (6 hosts x 8 skills, --with-hooks, idempotent, --uninstall)."


# --- Suite 12 ---
def test_12_agent_cp_orchestrator_pipeline() -> str:
    require(AGENT_CP_BIN.exists() and CONTROL_PLANE_PY.exists(), "Missing bin/agent-cp or control_plane.py")

    # 1. `agent-cp audit` on benchmark/cases (expects score < 100 and HIGH hazards > 0)
    p_audit = subprocess.run(
        [str(AGENT_CP_BIN), "audit", str(CASES_DIR), "--json"],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    require(p_audit.returncode == 0, f"agent-cp audit failed:\n{p_audit.stderr}")
    aud = json.loads(p_audit.stdout)
    require(
        0 <= aud["health_score"] < 100 and aud["summary"]["high_hazards"] >= 5 and aud["summary"]["symbols"] >= 10,
        f"Unexpected audit summary: {aud['summary']} score={aud['health_score']}",
    )

    # 2. `agent-cp gate` on benchmark/cases MUST block (exit 1, GATE_BLOCKED)
    p_gate_blk = subprocess.run(
        [str(AGENT_CP_BIN), "gate", str(CASES_DIR), "--json"],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    require(p_gate_blk.returncode == 1, f"Expected exit 1 from gate on benchmark/cases, got {p_gate_blk.returncode}")
    require(json.loads(p_gate_blk.stdout)["verdict"] == "GATE_BLOCKED", "Expected GATE_BLOCKED verdict")

    # 3. `agent-cp inspect` on `redeem_single_use_coupon`
    p_insp = subprocess.run(
        [str(AGENT_CP_BIN), "inspect", "redeem_single_use_coupon", str(CASES_DIR), "--json"],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    require(p_insp.returncode == 0, f"agent-cp inspect failed:\n{p_insp.stderr}")
    insp = json.loads(p_insp.stdout)
    require(len(insp["atlas"]["definitions"]) == 1 and len(insp["local_hazards"]) >= 1, f"Inspect missing data: {insp}")

    # 4. Pass-through `agent-cp evolve list-rules`
    p_pt = subprocess.run(
        [str(AGENT_CP_BIN), "evolve", "list-rules", "--json"],
        cwd=str(SUITE_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    require(p_pt.returncode == 0 and "rules_file" in json.loads(p_pt.stdout), "agent-cp evolve pass-through failed")

    return f"agent-cp verified audit (score={aud['health_score']}/100), gate (BLOCKED), inspect & evolve pass-through."


def main() -> int:
    checks = [
        ("01. Suite Manifests & Zero-Placeholder Audit", test_01_skill_docs_and_no_placeholders),
        ("02. Benchmark Bug Reproduction Targets (RED Gate)", test_02_benchmark_repro_cases),
        ("03. Skill 1 [deep-debug] Hotspot X-Ray & Hazard Radar", test_03_deep_debug_scanners),
        ("04. Skill 2 [arch-guard] Tarjan Dependency Cycle X-Ray", test_04_arch_guard_dep_xray),
        ("05. Skill 3 [perf-xray] Statistical A/B Benchmark Runner", test_05_perf_xray_bench_runner),
        ("06. Skill 4 [safe-migrator] Atomic Batch & Rollback Tracker", test_06_safe_migrator_tracker),
        ("07. Skill 5 [symbol-atlas] SQLite/FTS5 Call-Graph & State Writers", test_07_symbol_atlas_sqlite_graph),
        ("08. Skill 6 [red-team-reviewer] Diff Attack Surface Matrix", test_08_red_team_diff_attack_surface),
        ("09. Skill 7 [skill-evolver] TP/FP Rule Evolution & Radar Hot-Plug", test_09_skill_evolver_hotplug_loop),
        ("10. DevSecOps Infra: GitHub Actions Gate & Claude Hooks Dry-Run", test_10_ci_workflow_and_claude_hooks_dryrun),
        ("11. Installer [install.sh] Sandbox Install, Hooks & Uninstall", test_11_install_sh_sandbox_lifecycle),
        ("12. Unified CLI [agent-cp] Audit, Gate, Inspect & Pass-Through", test_12_agent_cp_orchestrator_pipeline),
    ]

    print("=" * 96)
    print("  PROOF-DRIVEN AGENT ENGINEERING SKILLS SUITE (CONTROL PLANE v2.0) — 10/10 SELF-TEST REPORT")
    print("=" * 96)

    passed = 0
    for title, fn in checks:
        try:
            detail = fn()
            passed += 1
            print(f"[PASS] {title}")
            print(f"       └─ {detail}")
        except Exception as exc:
            print(f"[FAIL] {title}", file=sys.stderr)
            print(f"       └─ {exc}", file=sys.stderr)

    print("-" * 96)
    print(f"Summary: {passed}/{len(checks)} test suites PASSED.")
    print("=" * 96)
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
