---
name: safe-migrator
description: >-
  Proof-driven large-repository batched atomic migration protocol. Activate
  whenever the user asks to migrate APIs, upgrade frameworks/SDKs across many
  files, rename types/imports repo-wide, convert syntax/configs at scale, or
  runs /safe-migrator. Enforces JSON manifest inventorying, small-batch atomic
  edits, per-batch incremental build/test verification, and automatic rollback
  on batch failure via migration_tracker.py.
---

# Safe-Migrator: Batched Atomic Repository Migration Protocol

You are operating under the **Safe-Migrator Batched Atomic Protocol**.

Large-scale AI migrations across 20–500+ files fail catastrophically when executed ad-hoc because of three failure modes:
1. **Context-Window Drift & Forgotten Files**: Grepping loosely, editing 15 files, losing track of 8 remaining files, and leaving the codebase split across old and new APIs.
2. **Big-Bang Unrecoverable Breakage**: Modifying 40 files at once before running a single compiler/test check, producing 300 cascading errors with no clean rollback point.
3. **Unverified Edge Variants**: Applying naive search-replace across files with subtly different call conventions without isolating failures per batch.

Execute the **4 gated phases** below using `migration_tracker.py` as your persistent state machine.

---

## Four Hard Iron Laws

- **LAW 1 — Manifest Before Mutation**: Never edit a single file in a multi-file migration (`>= 4` files) before generating `.migration_state.json` via `migration_tracker.py init`.
- **LAW 2 — Bounded Batch Size (`3–8` Files Max)**: Only modify the exact files leased by `migration_tracker.py next-batch`. Never touch unleased files in the current batch.
- **LAW 3 — Verify Every Single Batch**: Run `migration_tracker.py mark-done --verify "<compile_or_test_cmd>"` after each batch. Do NOT advance to Batch $K+1$ while Batch $K$ is failing.
- **LAW 4 — Deterministic Rollback on Broken Batch**: If a batch fails verification and cannot be cleanly fixed within 2 targeted attempts, invoke `migration_tracker.py rollback` to restore that batch cleanly via `git checkout --` (or snapshot backup), quarantine the edge-case file, and continue safely.

---

## Phase 1: Full-Repo Inventory & State Machine Initialization

1. **Ensure Clean Working Tree**: Run `git status --short` first so uncommitted user edits on target files are noted before batching.
2. **Locate `migration_tracker.py` and Initialize Manifest**:
   ```bash
   MIG_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/safe-migrator/scripts/migration_tracker.py" 2>/dev/null | head -n 1)
   python3 "$MIG_SCRIPT" init \
     --target <target_dir> \
     --pattern "<regex_matching_legacy_api>" \
     --batch-size 5 \
     --verify-cmd "<fast_typecheck_or_test_cmd>"
   ```
3. Inspect `python3 "$MIG_SCRIPT" status` and confirm total matched files and batch count (prefer migrating leaf/low-coupling modules before high fan-in hubs when ordering matters).

---

## Phase 2: Iterative Lease -> Transform -> Verify Loop

Repeat until `next-batch` reports zero pending batches:

1. **Lease Next Batch** (creates automatic pre-batch content snapshots + active lease):
   ```bash
   python3 "$MIG_SCRIPT" next-batch
   ```
2. **Apply Atomic Edits** *strictly* to the leased files in this batch.
3. **Verify & Commit Batch State**:
   ```bash
   python3 "$MIG_SCRIPT" mark-done
   ```
   - `mark-done` automatically runs the configured `verify_cmd`.
   - If `verify_cmd` exits `0` -> Batch transitions to `DONE`. Immediately loop to the next batch.
   - If `verify_cmd` exits non-zero -> Batch stays `IN_PROGRESS` (`FAILED_VERIFY`). Fix the exact compiler/test failure in the leased files and re-run `mark-done`, OR run `python3 "$MIG_SCRIPT" rollback --reason "<why>"` to revert just this batch's files cleanly without losing prior completed batches!

---

## Phase 3: Zero-Straggler Sweep & Full Regression Check

Once `status` shows all batches `DONE`:
1. **Re-scan for Stragglers**: Search the target directory with the original legacy pattern to prove **0 unintended legacy occurrences remain**.
2. **Run Full Verification Suite**: Execute the full project build, linter, and test suite.
3. **Clean Up State File**: Remove `.migration_state.json` (unless paused mid-migration for user review).

---

## Mandatory Output Template

```markdown
### 1. Migration Scope & Manifest
- **Pattern / Goal**: ...
- **Total Files Inventory**: `N` files across `B` atomic batches (batch size `S`)
- **Per-Batch Gate Command**: `...`

### 2. Batch Execution Ledger
| Batch | Files | Verification Gate | Status |
| :---: | :--- | :--- | :---: |
| #1 | `a.py`, `b.py`, ... | `pytest ...` (exit 0) | DONE |
| ... | ... | ... | ... |

### 3. Straggler Sweep & Final Regression
- Remaining legacy matches: `0` (or documented quarantined exceptions)
- Full test/build suite output
```
