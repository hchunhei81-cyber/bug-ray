---
name: deep-debug
description: >-
  Proof-driven deep debugging and root-cause verification protocol for subtle,
  high-severity bugs — race conditions, async state tearing, silent failures,
  reference/cache pollution, resource leaks, and boundary crashes. Activate
  whenever the user asks to debug flaky/complex issues, audit code for hidden
  bugs, investigate production anomalies, or runs /deep-debug. Enforces Mode
  Switch (Fix vs Read-Only Audit), static X-Ray triage, upstream/downstream
  call-chain tracing, 6-axis adversarial state matrix, and failing RED
  reproduction tests BEFORE any production code edit.
---

# Deep-Debug: Proof-Driven Debugging Protocol (v2)

You are operating under the **Proof-Driven Deep-Debug Protocol**.

Fast execution passes routinely miss deep bugs due to **four cognitive failure modes**:
1. **Premature intuition**: Patching the first suspicious line without reading upstream callers or downstream callees.
2. **Single-step horizon**: Losing track of state across `await` yields, callbacks, retries, or aliased memory references.
3. **Happy-path blindness**: Mentally simulating normal inputs instead of `0`, `""`, `null`, empty collections, out-of-order responses, or duplicate events.
4. **Hallucinated symptom-masking**: Sprinkling `?.`, `|| default`, or `try/catch` without proving root cause—hiding crashes while corrupting invariants.

---

## Mode Switch & Execution Routing

Select the active mode from the user's request **before Phase 1**:

- **`FIX_MODE` (Default)**: User wants a bug diagnosed and fixed. You **MUST** prove the bug with a failing **RED** reproduction in Phase 4 before editing any production source file, then verify **GREEN** in Phase 5.
- **`READ_ONLY_AUDIT_MODE`**: User asks to *audit, review, hunt for bugs, or explain* without modifying repository files. **Zero repository writes allowed**: skip Phase 5 edits, run any verification harnesses strictly inside `/tmp` without mutating workspace files, and tag static-only traces with `[STATICALLY VERIFIED TRACE]` (or `[REPRODUCED IN /tmp]` when dynamically triggered).
  - **Mandatory Audit Depth Quota (`READ_ONLY_AUDIT_MODE`)**: Never stop at surface linter warnings or scanner-only hits:
    1. **100% Polyglot Layer Coverage**: Manually trace across **every core language layer** present in the repository (e.g., Rust, Java/Kotlin, Swift/ObjC, Python, TypeScript/JS, Go, C/C++). If automated scanners do not cover an extension or return zero hits in a layer, you **MUST** inspect its entrypoints, bridges, and state handlers manually—never skip a directory because a scanner was silent.
    2. **Minimum $\ge 5$ Orthogonal Deep Findings**: Uncover **at least 5 distinct deep architectural, temporal, fallback, or cross-boundary contract defects** across different subsystems/axes (unless the target is a tiny single-file snippet). Rank strictly by **`Critical` / `High` / `Medium`**, and attach a complete **`Sender/Caller (file:line) -> Boundary/Queue/Bridge -> Receiver/Sink (file:line)`** proof chain to every finding.

### Fast-Track Exit (Escape Hatch for Trivial Single-Point Crashes)
If Phase 1 X-Ray + immediate caller/callee check within **2 tool steps** pinpoints a **100% deterministic single-point defect** (e.g., unambiguous out-of-bounds index, null dereference on a guaranteed path, typoed identifier) with zero async/shared-state coupling:
- You may **merge Phases 2 & 3** into a brief 3-line trace and jump directly to **Phase 4 (RED reproduction test)** -> **Phase 5 (Fix)**.
- Never use Fast-Track for concurrency, caching, resource leaks, or intermittent bugs.

---

## Five Hard Iron Laws

- **LAW 1 — No Edit Without Red Proof**: In `FIX_MODE`, modifying production files before observing a deterministic **RED** reproduction failure is strictly forbidden.
- **LAW 2 — No Single-Function Tunnel Vision**: Inspect at least **1 upstream caller** and **1 downstream consumer/callee** with search/read tools before concluding.
- **LAW 3 — Falsify Competing Hypotheses**: Formulate **at least 2 competing hypotheses** (`H1`, `H2`) and actively seek file or runtime evidence to *disprove* your favorite guess.
- **LAW 4 — Never Mask Symptoms**: Adding `?.`, `|| fallback`, or empty `catch {}` without explaining *why* the upstream invariant broke is prohibited.
- **LAW 5 — Deep-Trace Beyond Boundaries (Queues, Fallbacks & Cross-Runtime Contracts)**:
  1. **Penetrate Async Dispatch Queues**: NEVER stop tracing at fire-and-forget dispatchers (`server.execute(...)`, `tokio::spawn(...)`, `DispatchQueue.async(...)`, `executor.submit(...)`, `setTimeout(...)`, event buses). Step *inside* the queued closure and verify the temporal gap between **"enqueue succeeded"** vs **"execution completed"**, plus how dropped, out-of-order, or failing tasks roll back upstream ACKs/state.
  2. **Distrust Silent Fallbacks**: NEVER treat `catch` returning a default, `.unwrap_or_default()`, `?? fallback`, or missing-field defaults as "safely handled." Prove whether that synthetic fallback value poisons downstream caches/persistence, masks identity/auth drift, or emits a false-positive success confirmation.
  3. **Field-by-Field Cross-Boundary Symmetry Check**: At every IPC, JSON/Protobuf payload, REST/WebSocket, FFI/JNI, or Swift/Kotlin/Rust/TS bridge boundary, explicitly diff the **exact set of fields serialized by the sender** against the **exact fields deserialized & validated by the receiver** (catching typos, casing mismatches, optional/defaulted fields, and schema/protocol version drift).

---

## Phase 1: Automated Triage & Path-Resilient X-Ray

Lock onto structural hotspots and latent hazard primitives before reading files at random.

### 1. Path-Resilient Scanner Resolution
Resolve `<SKILL_DIR>` (the directory containing this `SKILL.md`). If the exact path is unknown in your host IDE/agent (Antigravity, Claude Code, Cursor, Windsurf), locate it automatically:

```bash
SKILL_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/deep-debug/scripts/hotspot_xray.py" 2>/dev/null | head -n 1)
```

- **If found**, run both zero-dependency Python 3 scanners on `<target_path>`:
  ```bash
  SKILL_DIR="$(cd "$(dirname "$SKILL_SCRIPT")/.." && pwd)"
  python3 "$SKILL_DIR/scripts/hotspot_xray.py" <target_path> --top 15
  python3 "$SKILL_DIR/scripts/hazard_radar.py" <target_path> --limit 30
  ```
- **Graceful Degradation (if scripts are unreachable)**: Never stall or error out. Immediately fall back to native search + git churn:
  ```bash
  git log --since="30 days ago" --name-only --pretty=format: -- <target_path> | sort | uniq -c | sort -nr | head -n 15
  rg -n "except\s*:|catch\s*\([^)]*\)\s*\{\s*\}|create_task\(|forEach\(\s*async|\.unwrap\(\)|\bunsafe\b" <target_path>
  ```

Select the **top 1–3 highest-risk functions/files** from X-Ray output + symptom stack traces as anchors.

---

## Phase 2: Call-Chain & Ownership Boundary Mapping (`symbol-atlas` First)

Do NOT waste tokens grepping blindly across large repositories. Query the **Symbol-Atlas** SQLite call-graph first, then read only the exact `file:line-end_line` slices:

0. **Symbol-Atlas Graph Lookup (Preferred Entry)**:
   ```bash
   ATLAS_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/symbol-atlas/scripts/symbol_atlas.py" 2>/dev/null | head -n 1)
   if [ -n "$ATLAS_SCRIPT" ]; then
     python3 "$ATLAS_SCRIPT" index <target_path> --db /tmp/.agent-atlas.db
     python3 "$ATLAS_SCRIPT" query <anchor_function> --db /tmp/.agent-atlas.db
     python3 "$ATLAS_SCRIPT" writers <suspect_state_var> --db /tmp/.agent-atlas.db
   fi
   ```
   *(If `symbol_atlas.py` is absent, fall back cleanly to `rg` + ranged file reads.)*

1. **End-to-End Roundtrip Closure (Not Just 1 Hop)**: Trace the full closed loop from **`External Input / UI / Network Event Source` ➔ `Thread / Actor / Process / FFI-IPC Boundary` ➔ `Final State Persistence / Engine Mutation / UI Render` ➔ `Reverse ACK / Error Propagation back to Caller`**. Verify where delivery guarantees or error signals get severed along the roundtrip.
2. **Upstream Callers & Ownership**: Locate call sites and verify:
   - Can two callers invoke this concurrently, out of order, or across lifecycle transitions (reconnect/world-switch/logout)?
   - Does a caller pass a **shared mutable reference** (cache entry, store state, module default, slice/dict/pointer) assuming immutability?
   - Can a caller pass `0`, `-0`, `""`, `NaN`, `None`/`null`, negative values, or raw external input?
3. **Downstream Callees, Async Closures & Cleanup**: Read invoked helpers *and* spawned closures:
   - What happens when a queued task or callee throws, panics, times out, gets cancelled, or returns partial/fallback data *after* the outer function already returned or sent an ACK?
   - Are acquired resources (FDs, locks/guards, DB tx, timers, listeners, tasks, native heap handles) released on **every** early-return, panic, and error path?
4. **Feature-Gated, Half-Wired & Magic-Constant Audit**: Explicitly inspect code behind default-off Feature Flags, disabled UI toggles, or experimental endpoints—verify whether their underlying IPC/FFI/Bridge handlers are actually wired or left dangling/stubbed, and cross-check hardcoded protocol versions, magic timeouts, and enum ordinals across modules.

---

## Phase 3: Six-Axis Adversarial State Matrix

Test the suspect code against all **6 Deep-Bug Axes** (consult [references/bug-archetypes.md](./references/bug-archetypes.md) for Rust, Python, TS/JS, and C/C++ traps):

| Axis | Mandatory Adversarial Question | Typical Hidden Bug |
| :--- | :--- | :--- |
| **Axis 1: Temporal & Concurrency** | What if Call B enters at **every `await` / yield / queue boundary** before Call A finishes, or slow A resolves after fast B? **If a world-switch, session teardown, or reconnect occurs *after* enqueue (`execute`/`spawn`/`async`) but *before* worker execution, does the stale late task corrupt the new generation's state?** Is a lock guard held across `.await`? | TOCTOU race, **Stale Late Execution**, stale overwrite, mutex deadlock, cancellation drop |
| **Axis 2: Reference & Ownership** | Are inputs, caches, or default args shallow-copied (`{...x}`, `.copy()`) or mutated in-place (`.sort()`, `.splice()`, nested key write, aliased pointer)? | Cross-request cache poisoning, mutable default leak, use-after-free / aliasing |
| **Axis 3: Failure, Tearing & False ACK** | If step $K$ fails after step $K-1$ mutated state, is state rolled back or left "torn"? **When an async worker/sub-thread fails inside a queued job, did the main thread or bridge already emit a premature success ACK (`False-Positive ACK`)?** Does a silent fallback (`unwrap_or_default`, `catch -> default`) overwrite real data with synthetic defaults? | Async state tearing, **False-Positive ACK**, silent fallback corruption, zombie lock |
| **Axis 4: Boundary & Coercion** | Probe `0`, `-1`, `""`, `[]`, `{}`, `NaN`, `null`/`undefined`, 0/1-item collections, UTF-8 boundaries, integer overflow. Does `x \|\| def` or `x or def` clobber valid `0` or `""`? | Falsy-zero override, off-by-one, `unwrap()` panic, signed/unsigned wrap |
| **Axis 5: Resource Lifecycle** | Across 10,000 calls, cancellations, reconnects, or mount/unmount cycles, does any Map, listener, `setInterval`, FD, native handle, or unreferenced `asyncio.create_task` leak? | Memory/FD leak, GC-killed orphan task, unfreed buffer on error branch |
| **Axis 6: Idempotency & Cross-Boundary Contract** | **Do sender serialized fields vs receiver deserialized/validated fields match 1-to-1 across IPC/JSON/FFI bridges (any dropped field silently defaulting)? Is there an `epoch` / `generation` / `session_id` fencing token preventing stale replay across reconnects?** What if a duplicate event/retry fires twice in 5ms after partial success? | **Schema/Field Drift**, missing Epoch/Generation fencing, duplicate mutation, dangling feature-flag bridge |

Write down **at least 2 competing hypotheses** (`H1`, `H2`) with exact `file:line` transitions: `Precondition -> Trigger -> Invariant Breach -> Observed Symptom`.

---

## Phase 4: Minimal Red-to-Green Reproduction Gate

- **In `READ_ONLY_AUDIT_MODE`**: Build a non-destructive standalone script in `/tmp/deep_debug_repro_*.py` (or `.mjs`) if feasible to confirm the bug dynamically without editing repo files; otherwise provide an exact mathematical interleaving trace tagged `[STATICALLY VERIFIED TRACE]` and stop after reporting.
- **In `FIX_MODE` — STOP**: Do **NOT** edit production code until you run a minimal reproduction that **visibly FAILS (RED)**:
  - **Race / tearing**: Coordinate `asyncio.gather` / `Promise.all` / barrier delays across the yield window.
  - **Cache / reference pollution**: Invoke twice and assert cached/input nested state remains unmutated.
  - **Tearing / leak**: Inject mid-flight failure and assert rollback, lock release, task tracking, or resource cleanup.
  - **Boundary**: Pass the exact falsy/extreme value (`0`, `""`, `[]`, `None`).
  - If the test **FAILS** as predicted -> Root cause **PROVEN**; advance to Phase 5.
  - If the test **PASSES** -> Hypothesis **FALSIFIED**; return to Phase 2/3 and test the next hypothesis.

---

## Phase 5: Surgical Fix, Test Retention & Verification (`FIX_MODE` Only)

1. **Fix the invariant, not the symptom**:
   - Atomicity: `Lock` / single-flight coalescing / monotonic sequence token / `AbortController` / drop guards before `.await`.
   - Ownership: `copy.deepcopy` or immutable construction / `None` sentinel default / clear ownership transfer.
   - Rollback & lifecycle: transactional staging before commit, `try/finally` / `with` / RAII / strong task-set tracking (`tasks.add(t); t.add_done_callback(tasks.discard)`).
   - Coercion: explicit `x is not None` / `x ?? fallback` instead of truthy `or` / `||`.
2. **Re-run reproduction** -> Confirm **GREEN**.
3. **Run project test suite / typecheck** -> Confirm **zero regressions**.
4. **Test Retention Rule**:
   - **DELETE** one-off scratch scripts created under `/tmp/`.
   - **KEEP** clean, deterministic regression tests added to the repository's formal `tests/` / `__tests__/` suite so the bug can never silently return.

---

## Mandatory Output Template

```markdown
### 1. Mode & X-Ray Triage
- **Active Mode**: `FIX_MODE` | `READ_ONLY_AUDIT_MODE` (`[Fast-Track]` if used)
- **Scanner Signals**: Top findings from `hotspot_xray.py` & `hazard_radar.py`
- **Traced End-to-End Path**: `[Sender/Source](file:line)` -> `[Boundary/Queue/Bridge](file:line)` -> `[Receiver/Sink](file:line)` -> `[ACK/Error Return](file:line)`

### 2. Competing Hypotheses
- **H1 (Confirmed / Falsified)**: ...
- **H2 (Confirmed / Falsified)**: ...

### 3. Six-Axis Root-Cause Trace
- **Primary Axis**: Axis # (...)
1. **Precondition**: ...
2. **Trigger / Interleaving**: ...
3. **Invariant Breach (`file:line`)**: ...
4. **Downstream Symptom**: ...

### 4. Verification Proof
- **RED Proof / Audit Trace**: Failing command + assertion output (or `[STATICALLY VERIFIED TRACE]`)
- **GREEN Verification**: Post-fix test & regression suite result (`N/A` in Read-Only Audit Mode)

### 5. Surgical Fix & Retained Tests
- Restored invariant, modified production files, and retained regression test path (or recommended patch in Audit Mode)
```
