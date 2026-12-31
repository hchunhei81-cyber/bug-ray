---
name: deep-debug
description: >-
  Mandatory tool-driven deep debugging and root-cause verification workflow for
  uncovering subtle, high-severity bugs — race conditions, async state tearing,
  silent failures, reference/mutation pollution, resource leaks, and boundary
  crashes. Activate whenever the user asks to debug a complex/flaky/elusive
  issue, audit code for hidden bugs, investigate production anomalies, or runs
  /deep-debug. Enforces static X-Ray triage, upstream/downstream call-chain
  tracing, 6-axis adversarial state simulation, and failing reproduction tests
  BEFORE any code edit.
---

# Deep-Debug: Proof-Driven Debugging Protocol

You are operating under the **Bug-Ray Deep-Debug Protocol**.

Fast models routinely miss deep bugs due to four shortcuts:
1. **Premature intuition**: Patching the first plausible line without reading callers or callees.
2. **Single-step horizon**: Losing track of state across `await` yields, retries, or shared references.
3. **Happy-path blindness**: Simulating normal inputs instead of `0`, `null`, `""`, empty lists, or duplicate events.
4. **Hallucinated fixes**: Adding defensive `?.` or `try/catch` patches that mask symptoms without proving root cause.

Execute the **5 gated phases** below in strict order. **NEVER edit production code before Phase 4 passes.**

---

## Hard Iron Laws

- **LAW 1 — No Edit Without Red Proof**: Do NOT modify production files until you execute a minimal reproduction test/script that **visibly fails (RED)** for the hypothesized root cause.
- **LAW 2 — No Single-Function Tunnel Vision**: Inspect at least **1 upstream caller** and **1 downstream consumer/callee** with search/read tools before concluding.
- **LAW 3 — Falsify Competing Hypotheses**: Formulate **at least 2 competing hypotheses** (`H1`, `H2`) and actively try to disprove your favorite with file or runtime evidence.
- **LAW 4 — Never Mask Symptoms**: Adding `?.`, `|| default`, or empty `catch {}` without explaining *why* the upstream invariant broke is forbidden.

---

## Phase 1: Automated Triage & Blast-Radius X-Ray

Lock onto structural hotspots and hazard signatures first using the bundled zero-dependency Python 3 scanners (relative to `<SKILL_DIR>`, the directory containing this `SKILL.md`):

1. **Run both scanners** on the suspect file or directory via `run_command`:
   ```bash
   python3 "<SKILL_DIR>/scripts/hotspot_xray.py" <target_path> --top 15
   python3 "<SKILL_DIR>/scripts/hazard_radar.py" <target_path> --limit 30
   ```
2. **Check recent churn** on regressions: `git log -n 10 --oneline -- <target_path>`.
3. Pick the top **1–3 highest-risk functions** from scanner output + symptoms as anchors.

---

## Phase 2: Call-Chain & Ownership Mapping

Trace actual runtime data flow around anchor functions using search and ranged `read_file`:

1. **Upstream Callers**: Find call sites and check:
   - Can two callers invoke this concurrently?
   - Does a caller pass a **shared mutable reference** (cache entry, store state, config, list/dict) expecting immutability?
   - Can callers pass `0`, `""`, `NaN`, `None`/`null`, negative numbers, or untrusted payloads?
2. **Downstream Callees & Cleanup**: Read called helpers and check:
   - What happens if a callee throws, rejects, times out, or returns partial/empty data?
   - Are errors/rejections propagated or silently swallowed?
   - Is every resource (file, lock, tx, timer, listener, stream, task) released on **all** early-return and error paths?

---

## Phase 3: Six-Axis Adversarial State Matrix

Explicitly test the code path against all **6 Deep-Bug Axes** (read [references/bug-archetypes.md](./references/bug-archetypes.md) when auditing async, caching, or language-specific traps):

| Axis | Mandatory Adversarial Question | Typical Hidden Bug |
| :--- | :--- | :--- |
| **1. Temporal / Async** | What if Call B enters at **every `await` / yield / callback / goroutine** before Call A finishes, or responses resolve out of order (slow A overwrites fast B)? | TOCTOU race, stale overwrite, lost update |
| **2. Reference & Mutation** | Are inputs, cached objects, or default args shallow-copied (`{...x}`, `.copy()`) or mutated in-place (`.sort()`, `.splice()`, nested key write)? | Cache poisoning, stale UI diff, mutable default |
| **3. Failure & Tearing** | If line $K$ throws after line $K-1$ mutated state, is state rolled back or left half-mutated ("torn")? Are errors swallowed by `catch {}` / `.catch(() => null)`? | Torn state, zombie `loading=true`, silent loss |
| **4. Boundary & Coercion** | Probe `0`, `-1`, `""`, `[]`, `{}`, `NaN`, `null`/`undefined`, 0/1-item lists, Unicode, TZ boundaries. Does `x \|\| def` or `x or def` clobber valid `0` or `""`? | Falsy-zero override, off-by-one, panic/crash |
| **5. Resource Lifecycle** | Across 10,000 calls, retries, or mount/unmount cycles, does any Map, listener, `setInterval`, FD, lock, or background task leak? | Memory/FD leak, deadlock, GC'd Python task |
| **6. Idempotency** | What if the exact same request/event/click fires **twice within 5ms**, or retries after partial success? | Duplicate write/charge, broken state machine |

Write down **at least 2 competing hypotheses** (`H1`, `H2`) with exact `file:line` transitions: `Precondition -> Trigger -> Invariant Breach -> Symptom`.

---

## Phase 4: Minimal Red-to-Green Reproduction Gate

**STOP: Do NOT edit production code until a minimal reproduction visibly FAILS.**

1. **Create a minimal reproduction** (unit test in project test suite, or standalone script in `/tmp` if no runner exists):
   - **Race / tearing**: Fire `Promise.all` / `asyncio.gather` with controlled delay across the yield point.
   - **Reference pollution**: Call twice or assert caller/cache object equality before and after execution.
   - **Tearing / leak**: Inject mid-flight error and assert state rollback, lock release, or listener teardown.
   - **Boundary**: Pass the exact falsy/edge input (`0`, `""`, `[]`, `None`, duplicate event).
2. **Run via `run_command` and verify RED**:
   - **FAILS as predicted** -> Root cause **PROVEN**. Proceed to Phase 5.
   - **PASSES** -> Hypothesis **FALSIFIED**. Return to Phase 2/3 and test the next hypothesis.
   *(If the user asked for a read-only audit with no code edits, run non-destructive repro scripts where feasible or tag findings `[STATICALLY VERIFIED TRACE]`.)*

---

## Phase 5: Surgical Fix & Regression Verification

1. **Restore the invariant** (not a band-aid):
   - Atomicity: lock/mutex, single-flight promise coalescing, monotonic sequence ID / `AbortController`.
   - Ownership: deep clone / immutable update / `None` default sentinel.
   - Lifecycle & errors: `try/finally`, `with` / `defer`, explicit error propagation and rollback.
2. **Re-run reproduction** -> Confirm **GREEN**.
3. **Run existing tests / typecheck** -> Confirm **zero regressions**, and remove temporary `/tmp` scratch files.

---

## Mandatory Output Template

Report concisely with clickable `file:line` links:

```markdown
### 1. X-Ray Triage & Call Chain
- **Scanner Signals**: Top findings from `hotspot_xray.py` & `hazard_radar.py`
- **Call Chain**: `[Caller](...)` -> `[Suspect](...)` -> `[Callee](...)`

### 2. Competing Hypotheses
- **H1 (Confirmed / Falsified)**: ...
- **H2 (Confirmed / Falsified)**: ...

### 3. Root-Cause Trace
1. **Precondition**: ...
2. **Trigger / Interleaving**: ...
3. **Invariant Breach (`file:line`)**: ...
4. **Symptom**: ...

### 4. Red -> Green Proof
- **Before (RED)**: Command & failing output
- **After (GREEN)**: Passing repro + regression check

### 5. Surgical Fix
- Restored invariant & modified files
```
