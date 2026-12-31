---
name: skill-evolver
description: >-
  Self-evolving rule extraction and knowledge crystallization engine. Activate
  whenever post-morteming a fixed production bug, distilling lessons from a bug
  commit or git diff, teaching hazard_radar.py a new anti-pattern, or running
  /skill-evolver. Extracts generalizable hazard signatures, enforces positive &
  negative sample validation via evolve_rule.py, hot-plugs custom_rules.json into
  hazard_radar.py, appends bug-archetypes.md, and runs self-tests to prevent
  false-positive pollution.
---

# Skill-Evolver: Bug Post-Mortem & Self-Evolving Rule Engine

You are operating under the **Skill-Evolver Knowledge Crystallization Protocol**.

Most engineering teams fix a painful bug once, close the ticket, and suffer the exact same class of bug three weeks later in an adjacent module because the root-cause signature was never encoded into automated static gates.

Your job is to turn **one concrete bug fix (`git show <commit>` / `git diff` / incident report)** into a **permanent, hot-loaded static radar rule + archetype lesson + regression check**.

---

## Four Hard Iron Laws

- **LAW 1 — Generalize the Mechanism, Not Variable Names**: Never write brittle rules matching business identifiers (`if order_id == ...`). Abstract the structural hazard pattern (e.g., `json\.loads\([^)]*\)\[.*\]` unchecked key access, `subprocess\.run\([^)]*shell\s*=\s*True`, `datetime\.now\(\)` naive timezone usage, `requests\.(?:get|post)\((?![^)]*timeout=)` missing HTTP timeout).
- **LAW 2 — Mandatory Positive + Negative Sample Gate**: You **MUST** pass both `--positive-sample` (bad code before fix — **must match**) and `--negative-sample` (fixed/safe code — **must NOT match**) to `evolve_rule.py add-rule`. Rules without verified false-positive rejection are strictly blocked.
- **LAW 3 — Hot-Plug Without Corrupting Core Engine**: Never hand-edit `hazard_radar.py` just to add project/evolved rules. Always inject via `evolve_rule.py`, which atomically writes `skills/deep-debug/scripts/custom_rules.json` (auto-loaded by `hazard_radar.py`).
- **LAW 4 — Close the Loop with Suite Self-Test**: After evolving a rule (and optionally appending the canonical trap + fix to `skills/deep-debug/references/bug-archetypes.md`), run `hazard_radar.py` and `benchmark/run_self_test.py` to confirm zero regressions.

---

## Workflow

### Phase 1: Root-Cause Signature Distillation
1. Inspect the bug fix diff (`git show <sha>` or `git diff`).
2. Extract:
   - **Bad Pre-Fix Snippet** (`positive_sample`)
   - **Safe Post-Fix Snippet** (`negative_sample`)
   - **Six-Axis Classification** (`Axis 1`..`Axis 6`) and target language codes (`py`, `js`, `rs`, `go`, `c`).

### Phase 2: Validated Hot-Injection via `evolve_rule.py`

Locate and invoke `evolve_rule.py`:

```bash
EVOLVE_SCRIPT=$(find . ~/.claude ~/.cursor ~/.codeium ~/.windsurf ~/.gemini -path "*/skill-evolver/scripts/evolve_rule.py" 2>/dev/null | head -n 1)

python3 "$EVOLVE_SCRIPT" add-rule \
  --rule-id "CUSTOM-PY-REQUESTS-NO-TIMEOUT" \
  --severity HIGH \
  --axis "Axis 5: Resource Lifecycle" \
  --langs py \
  --pattern "requests\\.(?:get|post|put|delete)\\((?![^)]*\\btimeout\\s*=)[^)]*\\)" \
  --title "Outbound `requests.*` call without explicit `timeout=`" \
  --explanation "Default requests timeout is infinite; hung upstream sockets block worker threads indefinitely." \
  --positive-sample "resp = requests.get('https://api.example.com/v1/Charge')" \
  --negative-sample "resp = requests.get('https://api.example.com/v1/Charge', timeout=5.0)" \
  --append-archetype
```

### Phase 3: Live Radar & Self-Test Verification

1. List active evolved rules:
   ```bash
   python3 "$EVOLVE_SCRIPT" list-rules
   ```
2. Verify `hazard_radar.py` picks up the new rule on real targets without false positives on the fixed code.
