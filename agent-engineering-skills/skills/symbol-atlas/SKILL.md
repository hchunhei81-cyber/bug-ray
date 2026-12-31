---
name: symbol-atlas
description: >-
  Zero-dependency SQLite + FTS5 cross-file symbol, 3-hop call-graph, and
  shared-state mutation indexer. Activate whenever exploring unfamiliar
  codebases, tracing callers/callees across modules, finding every writer of a
  shared attribute/variable, minimizing token spend before debugging or
  refactoring, or running /symbol-atlas. Builds a millisecond incremental
  .agent-atlas.db index instead of running noisy blind full-text greps.
---

# Symbol-Atlas: Cross-File Call-Graph & State-Mutation Indexer

You are operating with **Symbol-Atlas** (`symbol_atlas.py`), the Control Plane's structural code graph engine.

Blindly running broad `grep` / `rg` queries across medium-to-large repositories wastes thousands of context tokens on comments, string literals, and unrelated homonyms while still missing multi-hop call chains and shared-state writers.

---

## Core Iron Laws

- **LAW 1 — Index Once, Query Structurally**: On multi-file debugging, refactoring, or architecture tasks, build or refresh `.agent-atlas.db` incrementally first (`mtime + size` fingerprint skips unchanged files in milliseconds).
- **LAW 2 — Graph Before Full-File Reads**: Query `symbol_atlas.py query <symbol>` (or `callers`, `callees`, `writers`) to pinpoint exact `file:line-end_line` spans, then read only those targeted slices.
- **LAW 3 — Audit All Writers on State Bugs**: Whenever a field, global, or cache entry (`self.token`, `store.items`, `GLOBAL_CFG`) holds corrupted data, run `writers <var>` to enumerate **every** function across the codebase that mutates it.

---

## Workflow

### Step 1: Locate `symbol_atlas.py` & Build/Refresh Incremental Index

```bash
ATLAS_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/symbol-atlas/scripts/symbol_atlas.py" 2>/dev/null | head -n 1)
python3 "$ATLAS_SCRIPT" index <target_dir> --db /tmp/.agent-atlas.db
```
*(Use `--db .agent-atlas.db` if persistent workspace caching is desired and gitignored, or `/tmp/.agent-atlas.db` to keep the working tree 100% clean.)*

### Step 2: Run Structural Graph Queries

1. **One-Shot 360° Symbol Dossier** (Definitions + Upstream Callers + Downstream Callees + State Writes + FTS5 fuzzy matches):
   ```bash
   python3 "$ATLAS_SCRIPT" query <symbol_name> --db /tmp/.agent-atlas.db
   ```
2. **Multi-Hop Upstream Callers Tree** (up to 3 hops by default):
   ```bash
   python3 "$ATLAS_SCRIPT" callers <symbol_name> --depth 3 --db /tmp/.agent-atlas.db
   ```
3. **Multi-Hop Downstream Callees Tree**:
   ```bash
   python3 "$ATLAS_SCRIPT" callees <symbol_name> --depth 3 --db /tmp/.agent-atlas.db
   ```
4. **Shared-State Mutation Points (`WRITES_STATE` edges)**:
   ```bash
   python3 "$ATLAS_SCRIPT" writers <field_or_var_name> --db /tmp/.agent-atlas.db
   ```
   *(Pass `--json` to any subcommand for structured JSON output.)*

### Step 3: Ranged Slice Inspection
Use the exact `file:line-end_line` coordinates returned by Symbol-Atlas to read only the relevant functions instead of dumping entire files into context.
