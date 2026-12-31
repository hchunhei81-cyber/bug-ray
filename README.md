# Bug-Ray (`bug-ray`)

> **X-Ray Deep Debugging for Google Antigravity** — Empowering fast, lightweight models (e.g., *Helium* / *Flash*) to uncover subtle, production-grade bugs normally caught only by heavy reasoning models (e.g., *Carbon*).

[![Antigravity Native Plugin](https://img.shields.io/badge/Antigravity-Native_Plugin-38BDF8)](#installation)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero_(Python_3_Stdlib)-22C55E)](#bundled-static-x-ray-scanners)
[![License: MIT](https://img.shields.io/badge/License-MIT-F43F5E)](./LICENSE)

---

## Why Bug-Ray Exists (Design Philosophy)

Heavy reasoning models excel at deep debugging because they implicitly spend thousands of hidden thinking tokens simulating concurrent interleavings, tracing upstream/downstream ownership, and falsifying their own first impressions.

Lightweight, low-latency models fail on subtle bugs due to **four predictable cognitive shortcuts**:

| Lightweight Model Failure Mode | Typical Consequence | How `bug-ray` Eliminates It |
| :--- | :--- | :--- |
| **1. Premature Intuition** | Patches the first suspicious line without reading callers or callees. | **Phase 1 & 2 Gate**: Forces zero-dependency X-Ray scanning + mandatory upstream caller & downstream consumer tracing via local tools. |
| **2. Single-Step Horizon** | Fails to track state across `await` yields, callbacks, or shared object references. | **Phase 3 Adversarial Matrix**: Externalizes reasoning across 6 axes (Concurrency/TOCTOU, Reference Aliasing, Partial-Failure Tearing, Falsy/Boundary Coercion, Resource Leaks, Idempotency). |
| **3. Confirmation Bias** | Locks onto one guess and rationalizes everything around it. | **Competing Hypotheses Rule**: Requires $\ge 2$ explicit hypotheses (`H1`, `H2`) and forces active falsification. |
| **4. Hallucinated / Symptom-Masking Fixes** | Adds `?.`, `|| default`, or `try {} catch {}` without proving the bug existed—hiding crashes while corrupting state. | **Phase 4 Red-to-Green Iron Law**: Strictly forbids editing production code until a minimal reproduction test/script **visibly fails (RED)** for the hypothesized root cause. |

Instead of hoping a fast model "thinks harder", **Bug-Ray turns implicit reasoning into an explicit, tool-enforced execution protocol**.

---

## Repository Structure

```text
bug-ray/
├── plugin.json                                     # Native Antigravity plugin manifest
├── README.md                                       # Documentation, philosophy & usage guide
├── LICENSE                                         # MIT License
├── assets/
│   └── logo.svg                                    # High-contrast square vector icon (dark/light safe)
└── skills/
    └── deep-debug/
        ├── SKILL.md                                # 5-phase gated debugging protocol (< 8 KB lean context)
        ├── references/
        │   └── bug-archetypes.md                   # On-demand deep-bug traps & canonical fixes
        └── scripts/
            ├── hotspot_xray.py                     # AST/structural cyclomatic, nesting & async-yield ranker
            └── hazard_radar.py                     # Multi-language high-risk bug pattern scanner
```

> **Progressive Disclosure by Design**: `SKILL.md` is intentionally kept compact (~7.5 KB) so activating `/deep-debug` preserves context budget, while detailed language-specific bug patterns live in `references/bug-archetypes.md` and are loaded only when needed.

---

## How the 5-Phase `deep-debug` Workflow Operates

```mermaid
flowchart LR
    P1["Phase 1: Static X-Ray\nhotspot_xray + hazard_radar"] --> P2["Phase 2: Call-Chain Map\nUpstream Callers & Downstream Callees"]
    P2 --> P3["Phase 3: 6-Axis Matrix\n>=2 Competing Hypotheses"]
    P3 --> P4{"Phase 4: Repro Gate\nDoes Minimal Test FAIL?"}
    P4 -- "No (Passes)" --> P2
    P4 -- "Yes (RED Proven)" --> P5["Phase 5: Surgical Fix\nInvariant Restore + GREEN Verify"]
```

1. **Phase 1 — Automated Triage & Blast-Radius X-Ray**: Runs `hotspot_xray.py` and `hazard_radar.py` to mathematically rank high-risk functions instead of reading files at random.
2. **Phase 2 — Call-Chain & Ownership Mapping**: Uses local search and ranged file reads to inspect at least one upstream caller and one downstream consumer.
3. **Phase 3 — Six-Axis Adversarial State Matrix**: Evaluates temporal/async races, shallow-copy/reference mutation, mid-flight exception tearing, falsy-zero (`0` vs `null`) coercion, resource lifecycle leaks, and duplicate-event idempotency.
4. **Phase 4 — Minimal Red-to-Green Reproduction Gate**: Writes and executes a deterministic failing test (e.g., `Promise.all` / `asyncio.gather` barrier for race conditions) **before** any production code edit is allowed.
5. **Phase 5 — Surgical Root-Cause Fix**: Fixes the broken invariant (not the surface symptom), verifies the repro turns GREEN, and checks neighboring tests for regressions.

---

## Bundled Static X-Ray Scanners

Both scripts use **100% Python 3 standard library** (zero `pip` installs) and support **Python, JavaScript/TypeScript, Go, Rust, and Java/Kotlin**.

### 1. `hotspot_xray.py` — Cognitive & Async Tear Hotspot Locator
Uses Python's native `ast` module (for `.py`) and a structural brace/control-flow analyzer (for `.ts/.js/.go/.rs/.java/.kt`) to score every function by cyclomatic branching, maximum nesting depth, `await`/channel yield density, and fragmented early exits:

```bash
python3 skills/deep-debug/scripts/hotspot_xray.py ./src --top 10
```

Flags signals such as `[DEEP_NESTING(5)]`, `[MULTI_AWAIT_TEAR_RISK(3)]`, `[UNPROTECTED_ASYNC]`, and `[FRAGMENTED_EXITS(6)]`.

### 2. `hazard_radar.py` — Subtle Bug Archetype Scanner
Scans for 20+ high-signal latent bug signatures across 5 categories (`SILENT_FAILURE`, `ASYNC_RACE`, `STATE_MUTATION`, `RESOURCE_LEAK`, `BOUNDARY_COERCION`):

```bash
python3 skills/deep-debug/scripts/hazard_radar.py ./src --severity HIGH
```

Catches traps like:
- `Array.prototype.forEach(async ...)` & `new Promise(async ...)`
- Check-then-`await` TOCTOU windows on shared instance/cache state
- Untracked `asyncio.create_task(...)` (weak-ref GC bug) & Python mutable default arguments (`=[]`, `={}`)
- Empty `catch {}` / `.catch(() => null)` / `except: pass` silent failures
- Go `defer` inside `for` loops & ignored error returns
- Falsy numeric overrides (`offset || 10` / `timeout or 30` clobbering legitimate `0`)
- In-place `.sort()` / `.splice()` and shallow-copy nested reference aliasing

---

## Installation

### Option A: Workspace Plugin (Team / Project Scoped)
Clone or submodule `bug-ray` into `.agents/plugins/bug-ray` inside any project repository:

```bash
mkdir -p .agents/plugins
git clone https://github.com/<your-org>/bug-ray.git .agents/plugins/bug-ray
```

### Option B: Global Plugin (All Workspaces on Your Machine)
Install into your global Antigravity configuration directory:

```bash
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/<your-org>/bug-ray.git ~/.gemini/config/plugins/bug-ray
```
*(For local development of this repo, you can also symlink it: `ln -s "$(pwd)" ~/.gemini/config/plugins/bug-ray`.)*

Antigravity automatically discovers `plugin.json` and exposes the `deep-debug` skill immediately without requiring manual config edits.

---

## Usage Examples

Once installed, trigger `deep-debug` naturally or by naming `/deep-debug` — especially while running a fast model like **Helium**:

- **Intermittent / Concurrent Bug Investigation**
  > *"Use `/deep-debug` on `src/auth/tokenManager.ts` — users occasionally get logged out when multiple API requests fire simultaneously after token expiry."*

- **Silent Data Corruption / Reference Pollution**
  > *"Run `deep-debug` on `services/pricing/` — cached tenant discounts occasionally leak into subsequent requests with `amount = 0`."*

- **Proactive Deep Bug Audit**
  > *"Audit `pkg/worker/` with `deep-debug` for hidden race conditions, goroutine/resource leaks, or swallowed errors, and verify any critical finding with a minimal reproduction test."*

---

## License

Released under the [MIT License](./LICENSE).
