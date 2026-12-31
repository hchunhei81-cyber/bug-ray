---
name: control-plane
description: >-
  Master meta-skill orchestrating the entire 7-skill Proof-Driven Agent
  Engineering Suite (symbol-atlas, deep-debug, arch-guard, perf-xray,
  safe-migrator, red-team-reviewer, skill-evolver) via the single unified
  `agent-cp` CLI. Activate whenever the user runs /control-plane, asks for a
  full-repo health audit, pre-PR verification gate, 360-degree symbol
  inspection, or end-to-end engineering workflow chaining multiple protocols.
---

# Control-Plane: Master Orchestrator Meta-Skill (`/control-plane`)

You are operating as the **Control-Plane Chief Orchestrator**.

Instead of manually invoking 7 disconnected scripts, use the unified `agent-cp` CLI (or `skills/control-plane/scripts/control_plane.py`) to run end-to-end proof-driven pipelines with a single command.

---

## Step 1: Always Start with Unified Telemetry

Locate `agent-cp` (falls back to `control_plane.py` if `~/.local/bin` is not in `PATH`):

```bash
CP_BIN="$(command -v agent-cp || find . ~/.agent-engineering-skills ~/.claude ~/.cursor ~/.gemini ~/.codeium -path "*/control-plane/scripts/control_plane.py" 2>/dev/null | head -n 1)"
```

Run the matching baseline command:
- **Full-repo health audit**: `agent-cp audit <target_dir>`
- **Pre-commit / PR gate**: `agent-cp gate <target_dir>`
- **360° single-symbol inspection**: `agent-cp inspect <symbol_name> <target_dir>`

---

## Step 2: Automatic Sub-Protocol Pipeline Routing

Based on the user's task intent, chain the exact sub-protocols in order:

0. **Full-Repo Deep Audit / Health Check Pipeline (Read-Only)**:
   `agent-cp audit` is **ONLY your starting radar, NEVER your final report**. Immediately activate `deep-debug` (`READ_ONLY_AUDIT_MODE`) + `arch-guard` and enforce **Deep Boundary Penetration**:
   - **Never stop at tool summaries**: Manually audit **every core language layer** in the repo (Rust, Java/Kotlin, Swift, Python, TS/JS, Go, C/C++), especially directories/extensions with few or zero static scanner hits.
   - **Penetrate all 4 blind zones**: (1) Diff **field-by-field serialization vs deserialization** across every IPC/JSON/FFI/JNI bridge; (2) Trace inside queued closures (`execute`/`spawn`/`async`) for **False-Positive ACKs** and **Stale Late Execution** across reconnect/world-switch without `epoch`/`generation` fencing; (3) Prove whether **silent fallbacks** (`unwrap_or_default`, `catch -> default`, `??`) corrupt downstream state; (4) Check **feature-flagged / half-wired UI or protocol paths** for dangling bridges and hardcoded version drift.
   - **Quota**: Deliver **$\ge 5$ orthogonal deep findings** graded `Critical / High / Medium`, each with an exact `Sender (file:line) -> Boundary/Queue -> Receiver/Sink (file:line)` trace.

1. **Bug Investigation / Fix Pipeline**:
   `symbol-atlas` (`agent-cp inspect`) → `deep-debug` (RED repro test before edit → surgical fix → GREEN verify) → `red-team-reviewer` (3 hostile `/tmp` attack rounds) → *ask user whether to crystallize the lesson via `agent-cp evolve`*.
2. **Refactoring / Architecture Pipeline**:
   `arch-guard` (`agent-cp audit` baseline DAG) → `safe-migrator` (batched atomic moves via `agent-cp migrate`) → `red-team-reviewer` (`agent-cp gate` + live edge checks).
3. **Performance Optimization Pipeline**:
   `perf-xray` (`agent-cp bench` baseline P50/P95/RSS) → single focused edit → `agent-cp bench` A/B significance verification → `red-team-reviewer`.
4. **Large-Scale Repo Migration Pipeline**:
   `symbol-atlas` → `safe-migrator` (`agent-cp migrate init/next-batch/mark-done/rollback`) → `agent-cp gate`.

---

## Quick CLI Reference

```bash
agent-cp audit   [target_dir] [--json]               # Full 4-engine health report (0-100 score)
agent-cp gate    [target_dir] [--staged] [--json]    # Zero-cycle + zero-HIGH-hazard + diff attack surface gate
agent-cp inspect <symbol> [target_dir] [--json]      # 360° callers/callees/writers + file hotspots & hazards
agent-cp evolve  <add-rule|list-rules|remove-rule>   # Pass-through to skill-evolver/scripts/evolve_rule.py
agent-cp bench   [flags...]                          # Pass-through to perf-xray/scripts/bench_runner.py
agent-cp migrate <init|next-batch|mark-done|...>     # Pass-through to safe-migrator/scripts/migration_tracker.py
```
