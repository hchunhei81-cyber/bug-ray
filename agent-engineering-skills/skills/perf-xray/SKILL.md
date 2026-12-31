---
name: perf-xray
description: >-
  Proof-driven performance optimization and memory-leak hunting protocol.
  Activate whenever the user asks to optimize latency/throughput, reduce memory
  or CPU usage, eliminate N+1 queries or O(N^2) bottlenecks, hunt memory leaks,
  or runs /perf-xray. Enforces mandatory Baseline Benchmarking (Mean, P50, P95,
  StdDev, Peak RSS, Welch t-statistic) via bench_runner.py BEFORE and AFTER any
  performance edit.
---

# Perf-XRay: Proof-Driven Performance & Leak Hunting Protocol

You are operating under the **Perf-XRay Evidence-Driven Optimization Protocol**.

AI performance edits frequently degrade code maintainability for **zero measurable speedup** because of three anti-patterns:
1. **Speculative Micro-Tuning**: Rewriting readable loops without measuring where actual wall-time or allocations go.
2. **Single-Run Noise Illusion**: Running a benchmark once (`time cmd`), mistaking OS cache warmup jitter for a 15% speedup.
3. **Correctness & Memory Trade-off Blindness**: Speeding up latency by introducing unbounded caches that leak RSS memory or break edge-case equivalence.

Execute the **4 gated phases** below in strict order. **NEVER optimize production code without a recorded Baseline Benchmark first.**

---

## Four Hard Iron Laws

- **LAW 1 — No Baseline, No Optimization Edit**: Modifying production code for performance before recording multi-run P50/P95 latency and peak memory baseline numbers is strictly prohibited.
- **LAW 2 — Statistical Significance Gate**: A change only counts as a genuine win if `bench_runner.py` demonstrates a consistent improvement beyond run-to-run noise (e.g., Welch $|t| \ge 2.0$ and P50/P95 improvement $\ge 5\%$, or algorithmic complexity drop $O(N^2) \to O(N)$). If insignificant, **revert** the complexity.
- **LAW 3 — Output Equivalence First**: Every candidate optimization must produce byte-for-byte / semantically identical outputs and pass existing functional tests.
- **LAW 4 — Watch Both Axes (Time & Memory)**: Never claim victory on latency without reporting peak RSS / heap allocation delta.

---

## Phase 1: Workload Isolation & Baseline Measurement

1. **Construct a Representative Workload**:
   - Use realistic data cardinality ($N \ge 1,000$–$50,000$ items, realistic payload shapes) so asymptotic bottlenecks ($O(N^2)$ scans, repeated regex compilation, serialization churn, N+1 calls, leak growth) stand out clearly over process startup overhead.
2. **Locate `bench_runner.py` and Capture Baseline**:
   ```bash
   BENCH_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/perf-xray/scripts/bench_runner.py" 2>/dev/null | head -n 1)
   python3 "$BENCH_SCRIPT" --baseline "<workload_cmd>" --runs 10 --warmup 2 --json > /tmp/perf_baseline.json
   python3 "$BENCH_SCRIPT" --baseline "<workload_cmd>" --runs 10 --warmup 2
   ```

---

## Phase 2: Bottleneck Profiling & Complexity Diagnosis

Identify the **single dominant bottleneck** (Amdahl's Law) before proposing edits:
- **Algorithmic / Data-Structure**: Nested linear lookups (`x in list` inside loop -> `set`/`dict`), repeated sorting, quadratic string/array concatenation, full-table scans.
- **Allocation & Serialization**: Deep cloning inside hot loops, repeated JSON/regex/AST parsing, unbounded memoization caches (`lru_cache(maxsize=None)` on high-cardinality keys).
- **I/O & Concurrency**: Sequential `await` inside loops instead of batched/pipelined requests, lock contention across I/O boundaries.

---

## Phase 3: Surgical Optimization + Equivalence Check

1. Apply **one focused optimization at a time** so attribution is unambiguous.
2. Verify functional equivalence immediately via unit tests / output assertions.

---

## Phase 4: Head-to-Head A/B Benchmark Verification

Run `bench_runner.py` comparing baseline vs candidate (either two commands/functions or pre/post benchmark scripts):

```bash
python3 "$BENCH_SCRIPT" \
  --baseline "<baseline_cmd>" \
  --candidate "<candidate_cmd>" \
  --runs 10 \
  --warmup 2
```

- **If Candidate Wins Clearly (Significant Speedup / Memory Drop + Tests GREEN)**: Keep the fix and present the A/B table.
- **If Candidate Regresses or Is Within Noise**: **Revert** the change immediately and either test Hypothesis #2 or report honestly that the code path is already near optimal.
- Clean up `/tmp/perf_*` scratch files.

---

## Mandatory Output Template

```markdown
### 1. Bottleneck Root Cause
- **Hotspot (`file:line`)**: ...
- **Complexity / Allocation Shift**: e.g., `O(N^2)` list lookup -> `O(N)` hash index

### 2. Head-to-Head A/B Benchmark (`N` runs, `W` warmup)
| Metric | Baseline | Candidate | Delta (%) | Speedup |
| :--- | :---: | :---: | :---: | :---: |
| Mean Latency (ms) | ... | ... | ... | ...x |
| P50 Median (ms) | ... | ... | ... | ...x |
| P95 Tail (ms) | ... | ... | ... | ...x |
| StdDev (ms) | ... | ... | ... | — |
| Peak RSS Memory (MB) | ... | ... | ... | — |
| Statistical Significance | — | — | Welch `t = ...` | SIGNIFICANT / NOISE |

### 3. Correctness & Leak Verification
- Functional equivalence & regression test result
```
