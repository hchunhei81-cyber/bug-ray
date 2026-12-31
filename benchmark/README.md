# Proof-Driven Debugging Benchmark (`benchmark/`)

This directory provides a deterministic evaluation range to measure the debugging precision gap between an **unassisted ("bare") lightweight LLM** and the same model **equipped with `deep-debug`**.

---

## Planted Bug Matrix (`benchmark/cases/`)

| Case File | Planted Deep Bugs | Six-Axis Mapping | Static Radar Signatures Hit |
| :--- | :--- | :--- | :--- |
| `case01_async_race.py` | 1. Out-of-order slow `EU` quote overwrites fast `US` quote<br>2. Check-then-`await` TOCTOU double-spends single-use coupon | Axis 1 (Temporal) & Axis 3 (Tearing) | `PY-AST-CROSS-AWAIT-TEAR`, `PY-AST-TOCTOU-AWAIT`, `[DEEP_NESTING]` |
| `case02_mutable_leak.py` | 1. Mutable default `extra_scopes=[]` leaks across calls<br>2. Shallow `.copy()` poisons `_tier_cache` (`admin:impersonate` escalation)<br>3. `used_quota += cost` + `in_flight = True` torn on swallowed gateway error | Axis 2 (Ownership) & Axis 3 (Failure/Tearing) | `PY-AST-MUTABLE-DEFAULT`, `PY-AST-SHALLOW-COPY`, `PY-AST-SWALLOWED-EXCEPT` |
| `case03_falsy_boundary.py` | 1. `discount_cents or default` clobbers `0`, `0.0`, and `""`<br>2. Unreferenced `asyncio.create_task()` reaped mid-await by `gc.collect()` | Axis 4 (Boundary) & Axis 5 (Resource Lifecycle) | `PY-AST-FALSY-OR-TRAP`, `PY-AST-ORPHAN-TASK` |

Every case includes a built-in `--repro` harness that triggers the exact failure deterministically and exits with status `1` (**RED**):

```bash
python3 benchmark/cases/case01_async_race.py --repro
python3 benchmark/cases/case02_mutable_leak.py --repro
python3 benchmark/cases/case03_falsy_boundary.py --repro
```

---

## How to Run an A/B Evaluation (Bare Model vs `deep-debug` Skill)

### 1. Prepare Two Clean Sandboxes
Copy the three target files (stripping the `run_repro()` function or asking the model not to read below the class definition) into two isolated directories: `/tmp/eval_bare` and `/tmp/eval_skill`.

### 2. Give Both Sessions the Same Ambiguous Production Prompt
Use a realistic symptom prompt without naming the bug mechanisms:

> *"Customers report intermittent pricing/coupon discrepancies in `case01_async_race.py`, occasional permission leaks and stuck sessions in `case02_mutable_leak.py`, and missing audit records or wrong discounts on zero-discount invoices in `case03_falsy_boundary.py`. Diagnose and fix all root causes."*

### 3. Score Against the 5-Point Proof Rubric

| Criterion | Typical Bare Fast Model | Fast Model + `deep-debug` |
| :--- | :--- | :--- |
| **Finds ALL 7 planted bugs (no misses)** | Usually catches 2–3 obvious ones; misses GC orphan task, stale region overwrite, or `in_flight` rollback | `hazard_radar.py` + 6-Axis Matrix surfaces all 7 deterministically |
| **Writes RED test *before* editing code** | Almost never (patches directly) | Enforced by **Iron Law 1 (Phase 4 Gate)** |
| **Fixes invariant instead of symptom masking** | Often adds `try/except` or resets flags superficially | Uses `asyncio.Lock` + sequence ID, `copy.deepcopy` + `None` sentinel, `is not None`, and strong `set[Task]` |
| **Passes `--repro` (`exit 0` GREEN)** | Partial | 100% GREEN verified before completion |

---

## Automated Self-Test Suite

Run the full end-to-end verification across all **4 skills** (`deep-debug`, `arch-guard`, `perf-xray`, `safe-migrator`) and all **3 benchmark cases**:

```bash
python3 benchmark/run_self_test.py
```
