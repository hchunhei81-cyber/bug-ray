# Proof-Driven Agent Engineering Skills Suite — Control Plane v2.0 (`agent-engineering-skills`)

> **Turn Fast/Lightweight Coding Agents into Proof-Driven Senior Engineers.**  
> **8 Production Engineering Skills** (`control-plane` + 7 specialized protocols) + **One-Click Installer (`install.sh`)** + **Unified CLI (`agent-cp`)** + **SQLite/FTS5 Call-Graph Atlas** + **Self-Evolving Rule Engine** + **CI & Local Hooks Guardrails** · 100% Python 3.8+ Standard Library (`0` `pip` packages) · Compatible with **Claude Code**, **Cursor**, **Windsurf**, and **Google Antigravity**.

---

## Architecture Overview: Control Plane v2.0

Prompt-only guidelines degrade rapidly under long contexts or fast models. **Control Plane v2.0** backs every engineering workflow with deterministic CLI analyzers, SQLite/FTS5 call graphs, adversarial exploit gates, and hot-pluggable rule evolution:

| # | Skill | Core Iron Law | Zero-Dep Python Engine | Eliminated Failure Mode |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **[`deep-debug`](./skills/deep-debug/SKILL.md)** | **No Edit Without Red Proof** (`Fix` vs `Read-Only Audit` + `symbol-atlas` Phase 2 + Fast-Track) | `hotspot_xray.py` & `hazard_radar.py` (auto-loads `custom_rules.json`) | Intuition guessing, symptom masking (`?.` / empty `catch`), missed async races & GC orphan tasks |
| 2 | **[`arch-guard`](./skills/arch-guard/SKILL.md)** | **Zero Net-New Circular Dependencies & Locked Public Contracts** | `dep_xray.py` (Tarjan SCC cycle detector + Fan-In/Fan-Out hubs) | Refactorings introducing `A -> B -> A` import cycles or silent contract breakage |
| 3 | **[`perf-xray`](./skills/perf-xray/SKILL.md)** | **No Baseline Benchmark, No Optimization Edit** | `bench_runner.py` (P50/P95/StdDev + Peak RSS/Heap + Welch's $t$-test) | Single-run jitter illusions & latency micro-optimizations that leak memory |
| 4 | **[`safe-migrator`](./skills/safe-migrator/SKILL.md)** | **Manifest First -> Small Atomic Batches -> Verify or Rollback** | `migration_tracker.py` (`.migration_state.json` state machine) | 50-file big-bang edits leaving half-migrated stragglers and unrecoverable compile cascades |
| 5 | **[`symbol-atlas`](./skills/symbol-atlas/SKILL.md)** | **Index Once (`mtime+size`), Query Callers/Callees/State Writers Structurally** | `symbol_atlas.py` (`sqlite3` + FTS5 `.agent-atlas.db` incremental graph) | Token-burning blind `grep` sweeps that miss 3-hop call chains and shared-state mutation sites |
| 6 | **[`red-team-reviewer`](./skills/red-team-reviewer/SKILL.md)** | **Zero Trust in Author Claims; Survive 3 Live `/tmp` Sabotage Rounds** | `diff_attack_surface.py` (extracts diff signatures, inputs, `await` yields & state writes) | Polite "LGTM" reviews that miss race windows, falsy boundaries, and partial-failure state tearing |
| 7 | **[`skill-evolver`](./skills/skill-evolver/SKILL.md)** | **Crystallize Every Bug Fix into a TP/FP-Verified Static Rule** | `evolve_rule.py` (positive/negative sample gate -> hot-plugs `custom_rules.json` + `bug-archetypes.md`) | Fixing the same class of production bug repeatedly without institutionalizing static detection |
| 8 | **[`control-plane`](./skills/control-plane/SKILL.md)** | **One Command (`agent-cp`) to Orchestrate the Entire Suite** | `control_plane.py` (`audit` / `gate` / `inspect` + pass-through `evolve` / `bench` / `migrate`) | Running 7 disconnected scripts manually during complex debugging, refactors, or PR checks |

### DevSecOps Automation Infrastructure
- **GitHub Actions PR Gate**: [`.github/workflows/agent-xray-gate.yml`](./.github/workflows/agent-xray-gate.yml) blocks PRs introducing circular dependencies or unexempted `HIGH` hazard primitives on changed files and posts a Markdown attack-surface summary.
- **Claude Code Silent Guardrail Hooks**: [`hooks/claude-code-settings.example.json`](./hooks/claude-code-settings.example.json) runs `hazard_radar.py` + incremental `symbol_atlas.py` indexing automatically on file edits (`PostToolUse`) and checks `dep_xray.py` cycles before `git push` (`PreToolUse`).

---

## Full Repository Tree

```text
agent-engineering-skills/
├── README.md
├── .github/
│   └── workflows/
│       └── agent-xray-gate.yml                # PR incremental hazard & circular-dependency gate
├── hooks/
│   └── claude-code-settings.example.json      # Claude Code PostToolUse / PrePush hook template
├── skills/
│   ├── deep-debug/                            # [Skill 1] Proof-driven debugging (v2 + symbol-atlas + custom_rules)
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   │   ├── hotspot_xray.py
│   │   │   └── hazard_radar.py
│   │   └── references/
│   │       └── bug-archetypes.md
│   ├── arch-guard/                            # [Skill 2] Architectural boundary & Tarjan cycle guard
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── dep_xray.py
│   ├── perf-xray/                             # [Skill 3] Statistical A/B latency & RSS benchmark hunter
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── bench_runner.py
│   ├── safe-migrator/                         # [Skill 4] Batched atomic repo migration & rollback tracker
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── migration_tracker.py
│   ├── symbol-atlas/                          # [Skill 5] SQLite + FTS5 cross-file symbol & call-graph engine
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── symbol_atlas.py
│   ├── red-team-reviewer/                     # [Skill 6] Hostile diff attack-surface & 3-round exploit reviewer
│   │   ├── SKILL.md
│   │   └── scripts/
│   │       └── diff_attack_surface.py
│   └── skill-evolver/                         # [Skill 7] TP/FP-validated rule hot-plug & post-mortem evolver
│       ├── SKILL.md
│       └── scripts/
│           └── evolve_rule.py
└── benchmark/
    ├── README.md
    ├── cases/
    │   ├── case01_async_race.py
    │   ├── case02_mutable_leak.py
    │   └── case03_falsy_boundary.py
    └── run_self_test.py                       # 10/10 end-to-end verification suite
```

---

## One-Click Installation (All 8 Skills + `agent-cp` CLI)

### Remote One-Click Install (Recommended)
Automatically downloads the suite, mounts all **8 skills** across **Claude Code, Cursor, Google Antigravity, Windsurf, and `~/.agents/skills/`**, and registers the global `agent-cp` CLI command in `~/.local/bin/agent-cp`:

```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash
```

With optional Claude Code hooks or project-level Cursor rules:
```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash -s -- --with-hooks --project-rules
```

To uninstall cleanly:
```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash -s -- --uninstall
```

### Local Repo Install
```bash
./install.sh
```

---

## Quick Command Cheat Sheet

### Inside AI Chat (Slash Commands)
| Command | Purpose |
| :--- | :--- |
| `/control-plane <task>` | Master orchestrator — chains the right subset of all 7 protocols automatically |
| `/deep-debug <issue>` | Hunt subtle bugs (races, tearing, leaks, boundaries) with mandatory RED repro before edits |
| `/arch-guard <refactor>` | Safe refactoring with Tarjan cycle baseline & contract locking |
| `/perf-xray <target>` | Proof-driven optimization with P50/P95/RSS baseline & Welch's t-test |
| `/safe-migrator <goal>` | Batched atomic repo migration with per-batch verify & rollback |
| `/symbol-atlas <symbol>` | Cross-file symbol definitions, 3-hop callers/callees & shared-state writers |
| `/red-team-reviewer` | Hostile 3-round `/tmp` sabotage review on current `git diff` |
| `/skill-evolver` | Turn a bug fix into a TP/FP-verified rule in `custom_rules.json` |

### In Terminal (`agent-cp` Unified CLI)
```bash
# 1. Full 4-engine health audit (symbol-atlas + hotspot_xray + hazard_radar + dep_xray -> 0-100 score)
agent-cp audit .
agent-cp audit ./src --json

# 2. Pre-commit / PR gate (zero cycles + zero HIGH hazards + git diff attack surface)
agent-cp gate .
agent-cp gate . --staged

# 3. 360° single-symbol dossier (definitions + 3-hop call tree + state writers + local hazards)
agent-cp inspect <symbol_name> .

# 4. Pass-through to sub-engines
agent-cp evolve list-rules
agent-cp bench --py-baseline mod.py:v1 --py-candidate mod.py:v2 --runs 10
agent-cp migrate status
```

---

## Live Example (`examples/` → `result.md`)

Want to see `bug-ray` catch real multi-file bugs immediately? Try the bundled order & inventory playground in [`examples/`](./examples/README.md) (9 planted bugs across 4 Python files):

```bash
python3 examples/run_demo.py          # Run the buggy demo
agent-cp audit examples/              # One-command 4-engine scan
```

To validate its effectiveness on lightweight models, this test run was executed using **Helium (Low)** with the following prompt, producing the full audit report in **[`result.md`](./result.md)** (**9/9 planted bugs caught**: `1 Critical`, `6 High`, `2 Medium`):

- **Model**: Helium (Low)
- **Prompt**: `/deep-debug Help me find the bugs in examples/ and make a result.md,check carefully`

| # | Severity | Issue | Location |
| :-: | :---: | :--- | :--- |
| 1 | **Critical** | Async TOCTOU race causing oversell & balance overdraft | `examples/order_service.py:55-63` |
| 2 | **High** | Falsy `or` trap turning valid `0` / `0.0` into defaults | `examples/order_service.py:16-17` |
| 3 | **High** | `except Exception: pass` silently swallowing all errors | `examples/order_service.py:75-77` |
| 4 | **High** | Mutable default args (`items=[]`, `meta={}`) leaking state | `examples/inventory.py:30-37` |
| 5 | **High** | Internal cache dict reference returned directly | `examples/inventory.py:14-17` |
| 6 | **High** | Unreferenced `asyncio.create_task(...)` orphan task | `examples/notifier.py:23` |
| 7 | **High** | `sent_count += 1` updated before `_deliver()` succeeds | `examples/notifier.py:21-23` |
| 8 | **Medium** | Circular dependency (`inventory.py <-> order_service.py`) | `examples/inventory.py:51` |
| 9 | **Medium** | $O(N^2)$ nested duplicate check in `find_duplicate_skus()` | `examples/inventory.py:39-47` |

---

## Automated 12/12 Self-Verification

```bash
python3 benchmark/run_self_test.py
```
