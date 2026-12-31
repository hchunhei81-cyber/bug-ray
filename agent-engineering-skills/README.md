# Proof-Driven Agent Engineering Skills Suite (`agent-engineering-skills`)

> **Turn Fast/Lightweight Coding Agents into Proof-Driven Senior Engineers.**  
> Zero third-party dependencies (100% Python 3.8+ standard library) · Cross-agent compatible (**Claude Code**, **Cursor**, **Windsurf**, **Google Antigravity**) · Deterministic CLI verification gates.

---

## Architecture Overview: Why "Proof-Driven" Skills?

Most prompt-only skills tell an LLM *"please think carefully and don't introduce bugs."* Under tight latency budgets or long contexts, fast models ignore soft advice and revert to intuition guessing, single-run noise illusions, circular-import tangles, and unverified bulk edits.

This suite replaces soft advice with **four deterministic, tool-gated engineering protocols** backed by zero-dependency static analyzers, benchmark harnesses, and persistent JSON state machines:

| Skill | Core Iron Law | Bundled Zero-Dep Python Engine | Eliminated AI Failure Mode |
| :--- | :--- | :--- | :--- |
| **[`deep-debug`](./skills/deep-debug/SKILL.md)** | **No Edit Without Red Proof** (plus `Fix` vs `Read-Only Audit` mode switch & Fast-Track exit) | `hotspot_xray.py` (AST complexity + 30d Git churn) & `hazard_radar.py` (Python AST + Rust/TS/Go/C hazard primitives) | Premature intuition patches, symptom masking (`?.` / empty `catch`), missed async races & GC orphan tasks |
| **[`arch-guard`](./skills/arch-guard/SKILL.md)** | **Zero Net-New Circular Dependencies & Locked Public Contracts** | `dep_xray.py` (Tarjan SCC cycle extractor + Fan-In/Fan-Out & Instability $I$ analyzer for Py/JS/TS/Rust/C) | Refactorings that introduce hidden `A -> B -> A` import cycles or break downstream callers |
| **[`perf-xray`](./skills/perf-xray/SKILL.md)** | **No Baseline Benchmark, No Optimization Edit** | `bench_runner.py` (Warmup + Mean/P50/P95/StdDev + Peak RSS/Heap + two-sample Welch's $t$-test) | Speculative micro-optimizations based on single-run jitter or latency wins that leak memory |
| **[`safe-migrator`](./skills/safe-migrator/SKILL.md)** | **Manifest First -> Small Atomic Batches -> Verify or Rollback** | `migration_tracker.py` (`.migration_state.json` state machine: `init` / `next-batch` / `mark-done` / `status` / `rollback`) | 50-file "big-bang" migrations leaving half-migrated stragglers and unrecoverable compile cascades |

---

## Directory Layout

```text
agent-engineering-skills/
├── README.md
├── skills/
│   ├── deep-debug/
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   │   ├── hotspot_xray.py
│   │   │   └── hazard_radar.py
│   │   └── references/
│   │       └── bug-archetypes.md
│   ├── arch-guard/
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── dep_xray.py
│   ├── perf-xray/
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── bench_runner.py
│   └── safe-migrator/
│       ├── SKILL.md
│       └── scripts/
│           └── migration_tracker.py
└── benchmark/
    ├── README.md
    ├── cases/
    │   ├── case01_async_race.py
    │   ├── case02_mutable_leak.py
    │   └── case03_falsy_boundary.py
    └── run_self_test.py
```

---

## Cross-Agent Installation Guide

All scripts rely strictly on Python 3.8+ stdlib—**no `pip install` or virtual environment required**. Furthermore, every `SKILL.md` includes **Path-Resilient Discovery** (`find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini ...`) with graceful `rg` + `git log` fallback.

### 1. Claude Code (`~/.claude/skills/`)
Mount all 4 skills globally for every Claude Code session:

```bash
mkdir -p ~/.claude/skills
ln -snf "$(pwd)/skills/deep-debug"    ~/.claude/skills/deep-debug
ln -snf "$(pwd)/skills/arch-guard"    ~/.claude/skills/arch-guard
ln -snf "$(pwd)/skills/perf-xray"     ~/.claude/skills/perf-xray
ln -snf "$(pwd)/skills/safe-migrator" ~/.claude/skills/safe-migrator
```
*(Or copy/symlink `skills/*` into `<your-repo>/.claude/skills/` for project-scoped team sharing.)*

### 2. Cursor (`~/.cursor/skills/` or `.cursor/rules/`)
- **Cursor Agent Skills (Global)**:
  ```bash
  mkdir -p ~/.cursor/skills
  for s in deep-debug arch-guard perf-xray safe-migrator; do
    ln -snf "$(pwd)/skills/$s" "$HOME/.cursor/skills/$s"
  done
  ```
- **Project-Scoped `.cursor/rules/`**: Reference or symlink each `SKILL.md` as `<repo>/.cursor/rules/<skill-name>.mdc` when sharing rules via Git.

### 3. Windsurf (`~/.codeium/windsurf/skills/` or `.windsurf/skills/`)
```bash
mkdir -p ~/.codeium/windsurf/skills
for s in deep-debug arch-guard perf-xray safe-migrator; do
  ln -snf "$(pwd)/skills/$s" "$HOME/.codeium/windsurf/skills/$s"
done
```

### 4. Google Antigravity (`~/.gemini/config/skills/` or `.agents/skills/`)
```bash
mkdir -p ~/.gemini/config/skills
for s in deep-debug arch-guard perf-xray safe-migrator; do
  ln -snf "$(pwd)/skills/$s" "$HOME/.gemini/config/skills/$s"
done
```

---

## Real-World Comparison: Bare Fast Model vs Proof-Driven Suite

### Example A — Intermittent Race & Orphan Task (`deep-debug`)
- **Bare Model Behavior**: Reads `InvoiceDispatcher.create_invoice`, misses that `discount_cents=0` is clobbered by `discount_cents or self.default_discount_cents`, misses that `asyncio.create_task(...)` has no strong reference and gets reaped by Python GC mid-`await`, and slaps a `try/except` around webhook delivery.
- **With `deep-debug`**:
  1. `hazard_radar.py` immediately flags `PY-AST-FALSY-OR-TRAP` (Axis 4) and `PY-AST-ORPHAN-TASK` (Axis 5) with exact line numbers.
  2. Model runs Phase 4 reproduction (`--repro`), observes deterministic **RED** assertions, replaces `or` with explicit `is not None` checks, binds tasks to `self._bg_tasks: set[asyncio.Task]` with `add_done_callback(discard)`, and proves **GREEN**.

### Example B — Monolith Module Split (`arch-guard`)
- **Bare Model Behavior**: Splits `billing.py` into `orders.py` and `discounts.py` that import each other at module top-level, triggering `ImportError: cannot import name ... from partially initialized module`.
- **With `arch-guard`**: Captures baseline DAG via `dep_xray.py`, extracts shared types into leaf `models.py`, and verifies `Circular SCCs: 0` post-refactor.

### Example C — Hot-Path Optimization (`perf-xray`)
- **With `perf-xray`**: Runs `bench_runner.py --py-baseline mod.py:v1 --py-candidate mod.py:v2 --runs 10`, verifying `25.4x` speedup (`Welch t = +42.8`, `SIGNIFICANT_FASTER`) and checking `Peak Heap (KB)` delta before committing.

### Example D — 120-File SDK Upgrade (`safe-migrator`)
- **With `safe-migrator`**: Initializes `.migration_state.json` in 5-file batches, runs `pytest` / `tsc --noEmit` on every `mark-done`, and automatically rolls back Batch #7 via `migration_tracker.py rollback` when a macro edge case fails compilation—keeping Batches #1–#6 intact.

---

## Quick Verification & Benchmark Range

Run the complete self-verification suite (validates all 5 CLI engines in JSON & table modes, tests Tarjan cycle detection, runs statistical A/B benchmarking, exercises migration rollback, and triggers all 3 RED bug reproduction targets):

```bash
python3 benchmark/run_self_test.py
```
