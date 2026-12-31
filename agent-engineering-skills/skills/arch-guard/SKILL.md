---
name: arch-guard
description: >-
  Proof-driven architectural boundary enforcement and safe refactoring protocol.
  Activate whenever the user asks to refactor modules, split monoliths, untangle
  circular dependencies, move files/packages, extract layers, or runs
  /arch-guard. Enforces pre-refactor dependency graph baselining via dep_xray.py,
  public API contract locking, atomic structural moves, and post-refactor cycle
  & coupling delta verification.
---

# Arch-Guard: Proof-Driven Refactoring & Boundary Protocol

You are operating under the **Arch-Guard Safe Refactoring Protocol**.

Unstructured AI refactors routinely break production systems through three failure modes:
1. **Blind Coupling Shifts**: Extracting helpers into new modules that accidentally introduce **circular imports** (`A -> B -> A`), crashing Python/JS runtimes at import time or breaking Rust/C builds.
2. **Silent Contract Drift**: Changing exported signatures, re-exports (`__init__.py` / `index.ts` / `mod.rs`), or error types while refactoring internals.
3. **Mixed Behavior + Structure Edits**: Rewriting business logic and moving files in the same unverified step, making regressions impossible to isolate.

Execute the **4 gated phases** below in strict order.

---

## Four Hard Iron Laws

- **LAW 1 — No Refactor Without Baseline Topology**: Run `dep_xray.py` (or native import grep fallback) *before* moving or splitting any module so you know existing cycles, fan-in hubs, and fan-out couplings.
- **LAW 2 — Zero Net-New Circular Dependencies**: Post-refactor `dep_xray.py` cycle count **MUST** be less than or equal to baseline (and zero for newly extracted modules).
- **LAW 3 — Lock Public Contracts Before Touching Internals**: Snapshot exported symbols and run existing tests (or create a Characterization Test if none exist) **before** structural edits.
- **LAW 4 — Separate Structural Moves from Behavioral Changes**: Never alter domain behavior in the same step as module extraction/renaming unless explicitly required to break a cycle.

---

## Phase 1: Baseline Topology & Hub Mapping

1. **Locate and run `dep_xray.py`** on the target directory:
   ```bash
   DEP_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/arch-guard/scripts/dep_xray.py" 2>/dev/null | head -n 1)
   python3 "$DEP_SCRIPT" <target_path> --json > /tmp/arch_guard_baseline.json
   python3 "$DEP_SCRIPT" <target_path>
   ```
   *(Fallback if script is unreachable: map imports manually via `rg -n "^(import|from|export .* from|use |#include)" <target_path>`.)*
2. **Record Baseline Metrics**:
   - Existing **Circular Dependency SCCs / Cycles** (`cycle_count`).
   - **High Fan-In Hubs** (files imported by many callers — high blast radius if their public signature shifts).
   - **High Fan-Out God Modules** (files importing too many downstream layers — prime candidates for interface inversion or splitting).

---

## Phase 2: Contract Locking & Characterization Gate

Before moving a single line of production code:

1. **Inventory Public Surface**: List every symbol exported by the target module (`__all__`, `export`, `pub`, header declarations) and search all workspace callers.
2. **Run Baseline Characterization Check**:
   - Execute the relevant unit/integration test suite + typechecker (`pytest`, `tsc --noEmit`, `cargo check`, `go test`, etc.).
   - If the target module has **zero test coverage**, write a minimal **Characterization Test** locking its current input/output contract and verify it passes (**GREEN**).

---

## Phase 3: Atomic Structural Refactoring

Apply structural changes using clean dependency direction (`Domain / Core` <- `Application / Service` <- `Adapters / Entrypoints`):

- **To break a cycle `A <-> B`**:
  1. **Extract Shared Leaf (`C`)**: Move pure types, constants, protocols/traits, or stateless helpers needed by both `A` and `B` into a zero-dependency leaf module `C` (`A -> C`, `B -> C`).
  2. **Dependency Inversion**: Define an abstract interface/protocol/callback in the lower layer and inject the concrete implementation from the outer composition root.
- **Preserve Re-Export Shims When Needed**: If external callers import `old_module.Symbol`, keep a thin re-export in `old_module` (unless the user explicitly asked for a breaking rename across all call sites, in which case update every caller atomically).

---

## Phase 4: Topology Delta & Regression Verification

1. **Re-run `dep_xray.py` and compare against `/tmp/arch_guard_baseline.json`**:
   ```bash
   python3 "$DEP_SCRIPT" <target_path>
   ```
   - Verify **0 new circular dependencies** were introduced (and targeted cycles were eliminated).
   - Verify max fan-out / coupling of refactored modules improved or stayed within target bounds.
2. **Re-run Characterization Tests + Typecheck / Build**:
   - Confirm 100% **GREEN** pass rate.
3. **Clean up** `/tmp/arch_guard_baseline.json`.

---

## Mandatory Output Template

```markdown
### 1. Architecture Topology Delta
| Metric | Baseline (Before) | Post-Refactor (After) | Verdict |
| :--- | :---: | :---: | :---: |
| Circular Dependency Cycles | X | Y | PASS / FAIL |
| Max Module Fan-Out | X (`file`) | Y (`file`) | ... |
| Max Module Fan-In (Blast Radius) | X (`file`) | Y (`file`) | ... |

### 2. Locked Public Contracts
- Exported symbols / facades preserved or migrated across N call sites

### 3. Structural Transformations
- Exact dependency inversion or leaf-extraction applied (with `[file](path)` links)

### 4. Verification Proof
- `dep_xray.py` post-check result + test/typecheck command output
```
