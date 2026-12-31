#!/usr/bin/env python3
"""
Bug-Ray Hazard Radar (hazard_radar.py)
Zero-dependency static scanner that flags subtle, high-severity bug archetypes
across Python, JavaScript/TypeScript, Go, Rust, and Java/Kotlin codebases.

Categories detected:
  - SILENT_FAILURE      Swallowed exceptions, empty catch blocks, ignored errors
  - ASYNC_RACE          Floating promises/tasks, check-then-act across await, shared state mutation after yield
  - STATE_MUTATION      Mutable default args, shallow-copy/reference aliasing traps, in-place sort/splice on props/state
  - RESOURCE_LEAK       Unclosed handles, timers/intervals/listeners without cleanup, unbounded caches
  - BOUNDARY_COERCION   Truthy/falsy zero- traps (`||` vs `??`), float equality, unchecked parse/index access
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Pattern, Tuple

IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    ".next",
    ".nuxt",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "vendor",
    "coverage",
    ".agents",
    ".gemini",
}

EXT_LANG = {
    ".py": "py",
    ".js": "js",
    ".jsx": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".go": "go",
    ".rs": "rs",
    ".java": "jvm",
    ".kt": "jvm",
}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: str
    severity: str  # HIGH | MEDIUM
    langs: Tuple[str, ...]
    pattern: Pattern[str]
    title: str
    why: str
    multiline: bool = False


@dataclass
class Finding:
    severity: str
    category: str
    rule_id: str
    file: str
    line: int
    title: str
    snippet: str
    why: str


RULES: List[Rule] = [
    # --- SILENT_FAILURE ---
    Rule(
        rule_id="SF-PY-BARE-EXCEPT",
        category="SILENT_FAILURE",
        severity="HIGH",
        langs=("py",),
        pattern=re.compile(
            r"^\s*except(?:\s+[\w., ()]+)?\s*:\s*\n\s*(?:pass|\.\.\.|return(?:\s+None)?)\s*(?:#.*)?$",
            re.MULTILINE,
        ),
        title="Swallowed exception (`except: pass / return None`)",
        why="Masks real runtime failures and corrupts downstream state silently.",
        multiline=True,
    ),
    Rule(
        rule_id="SF-JS-EMPTY-CATCH",
        category="SILENT_FAILURE",
        severity="HIGH",
        langs=("js", "jvm"),
        pattern=re.compile(
            r"catch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*\s*|/\*[\s\S]*?\*/\s*)*\}",
            re.MULTILINE,
        ),
        title="Empty `catch {}` block",
        why="Swallows rejected promises or exceptions without logging, rethrowing, or recovery.",
        multiline=True,
    ),
    Rule(
        rule_id="SF-JS-PROMISE-NOOP-CATCH",
        category="SILENT_FAILURE",
        severity="HIGH",
        langs=("js",),
        pattern=re.compile(r"\.catch\(\s*(?:\(\)|[a-zA-Z_$][\w$]*)\s*=>\s*(?:null|undefined|\{\s*\}|false)\s*\)"),
        title="Promise `.catch(() => {})` no-op handler",
        why="Converts async rejection into `undefined`/`null`, causing delayed TypeError far from root cause.",
    ),
    Rule(
        rule_id="SF-GO-IGNORED-ERR",
        category="SILENT_FAILURE",
        severity="HIGH",
        langs=("go",),
        pattern=re.compile(r"^\s*(?:[\w,\s]+,\s*)?_\s*:?=\s*[\w.]+\([^)]*\)", re.MULTILINE),
        title="Blank-assigned return value (`_ = fn()` / `val, _ := fn()`)",
        why="Check if discarded value is an `error` or cancel function; ignored errors cause silent partial writes.",
    ),
    Rule(
        rule_id="SF-RS-LET-UNDERSCORE",
        category="SILENT_FAILURE",
        severity="MEDIUM",
        langs=("rs",),
        pattern=re.compile(r"\blet\s+_\s*=\s*[^;]+;"),
        title="Discarded `Result` / future via `let _ = ...`",
        why="Silently drops `Result::Err` or detaches/drops a `Future` without awaiting it.",
    ),
    # --- ASYNC_RACE ---
    Rule(
        rule_id="AR-PY-CREATE-TASK-UNTRACKED",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("py",),
        pattern=re.compile(r"^\s*(?:asyncio\.)?(?:create_task|ensure_future)\s*\(", re.MULTILINE),
        title="Fire-and-forget `asyncio.create_task(...)` without keeping reference",
        why="Python's event loop only keeps weak refs to tasks; unreferenced tasks can be GC'd mid-execution and hide exceptions.",
    ),
    Rule(
        rule_id="AR-JS-ASYNC-FOREACH",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("js",),
        pattern=re.compile(r"\.forEach\(\s*async\b"),
        title="`Array.prototype.forEach(async ...)`",
        why="`forEach` does not await promises; callbacks race concurrently, errors escape try/catch, and outer function returns early.",
    ),
    Rule(
        rule_id="AR-JS-ASYNC-EXECUTOR",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("js",),
        pattern=re.compile(r"new\s+Promise\s*\(\s*async\b"),
        title="`new Promise(async (resolve, reject) => ...)`",
        why="Async errors thrown after an `await` inside a Promise executor are not caught by `reject` cleanly and leak race windows.",
    ),
    Rule(
        rule_id="AR-JS-CHECK-AWAIT-ACT",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("js",),
        pattern=re.compile(
            r"if\s*\([^)]*(?:this\.|state\.|cache|lock|pending|loading)[^)]*\)\s*\{[^\n{}]*\n(?:[^\n{}]*\n){0,4}[^\n{}]*\bawait\b",
            re.MULTILINE,
        ),
        title="Check-then-`await` on shared state (TOCTOU race window)",
        why="State checked before `await` may be stale when execution resumes; two concurrent callers can both pass the guard.",
        multiline=True,
    ),
    Rule(
        rule_id="AR-PY-CHECK-AWAIT-ACT",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("py",),
        pattern=re.compile(
            r"^\s*if\s+[^\n:]*(?:self\.|cls\.|cache|lock|state|pending)[^\n:]*:\s*\n(?:[ \t]+[^\n]+\n){0,4}[ \t]+[^\n]*\bawait\b",
            re.MULTILINE,
        ),
        title="Check-then-`await` on shared attribute/cache (TOCTOU race window)",
        why="Another coroutine can mutate `self.*` or cache during `await`, violating the `if` precondition.",
        multiline=True,
    ),
    Rule(
        rule_id="AR-GO-LOOP-GOROUTINE",
        category="ASYNC_RACE",
        severity="HIGH",
        langs=("go",),
        pattern=re.compile(
            r"for\s+[^{]+\{\s*(?:[^\n]*\n){0,5}\s*go\s+func\s*\(\s*\)",
            re.MULTILINE,
        ),
        title="Goroutine closure inside `for` loop without explicit parameter capture",
        why="Verify Go version (<1.22 shares loop var) and check whether captured outer slice/map/pointer is mutated concurrently.",
        multiline=True,
    ),
    # --- STATE_MUTATION ---
    Rule(
        rule_id="SM-PY-MUTABLE-DEFAULT",
        category="STATE_MUTATION",
        severity="HIGH",
        langs=("py",),
        pattern=re.compile(r"def\s+\w+\s*\([^)]*=\s*(?:\[\s*\]|\{\s*\}|set\(\))\s*[,)]", re.MULTILINE),
        title="Mutable default argument (`=[]` / `={}` / `=set()`)",
        why="Default object is allocated once at function definition time and shared/polluted across all subsequent calls.",
        multiline=True,
    ),
    Rule(
        rule_id="SM-PY-SHALLOW-COPY",
        category="STATE_MUTATION",
        severity="MEDIUM",
        langs=("py",),
        pattern=re.compile(r"(?:\.copy\(\)|\bdict\([\w.]+\)|\blist\([\w.]+\))\s*"),
        title="Shallow copy (`.copy()` / `dict()` / `list()`) — verify nested mutation",
        why="Nested dicts/lists still alias the original reference; mutating inner keys corrupts caller or cache state.",
    ),
    Rule(
        rule_id="SM-JS-SHALLOW-SPREAD-MUTATE",
        category="STATE_MUTATION",
        severity="MEDIUM",
        langs=("js",),
        pattern=re.compile(r"(?:Object\.assign\(\s*\{\s*\}|\{\s*\.\.\.[\w.$]+\s*\})"),
        title="Shallow object clone (`{ ...obj }` / `Object.assign({}, ...)`) — verify nested refs",
        why="Top-level spread still shares nested objects/arrays by reference; mutating `clone.nested.x` mutates source state.",
    ),
    Rule(
        rule_id="SM-JS-INPLACE-ARRAY-MUTATION",
        category="STATE_MUTATION",
        severity="MEDIUM",
        langs=("js",),
        pattern=re.compile(r"\b(?:props|state|items|list|data)\b[\w.[\]]*\.(?:sort|reverse|splice)\s*\("),
        title="In-place array mutation (`.sort()` / `.reverse()` / `.splice()`) on shared array",
        why="Mutates the underlying array reference directly, causing React/Vue stale-diff bugs or caller reference pollution.",
    ),
    # --- RESOURCE_LEAK ---
    Rule(
        rule_id="RL-PY-OPEN-NO-WITH",
        category="RESOURCE_LEAK",
        severity="MEDIUM",
        langs=("py",),
        pattern=re.compile(r"^\s*\w+\s*=\s*open\s*\(", re.MULTILINE),
        title="File `open()` assigned directly without `with` context manager",
        why="If an exception occurs before `.close()`, the file descriptor leaks.",
    ),
    Rule(
        rule_id="RL-JS-INTERVAL-LISTENER",
        category="RESOURCE_LEAK",
        severity="MEDIUM",
        langs=("js",),
        pattern=re.compile(r"\b(?:setInterval|addEventListener)\s*\("),
        title="`setInterval` / `addEventListener` — verify matching teardown",
        why="Without `clearInterval` / `removeEventListener` (or `{ once: true }` / `AbortSignal`), closures and DOM/listeners leak across mounts/requests.",
    ),
    Rule(
        rule_id="RL-GO-DEFER-IN-LOOP",
        category="RESOURCE_LEAK",
        severity="HIGH",
        langs=("go",),
        pattern=re.compile(
            r"for\s+[^{]+\{\s*(?:[^\n]*\n){0,12}[^\n]*\bdefer\s+",
            re.MULTILINE,
        ),
        title="`defer` inside `for` loop",
        why="Deferred calls only execute when the enclosing function returns, not at loop iteration end — exhausting FDs/locks/memory.",
        multiline=True,
    ),
    # --- BOUNDARY_COERCION ---
    Rule(
        rule_id="BC-JS-OR-FALSY-TRAP",
        category="BOUNDARY_COERCION",
        severity="MEDIUM",
        langs=("js",),
        pattern=re.compile(
            r"\b(?:count|index|idx|offset|limit|page|port|timeout|delay|price|amount|score|size|length|width|height|retries)\b\s*\|\|\s*[^|]"
        ),
        title="Logical OR (`||`) fallback on numeric variable (`0` treated as missing)",
        why="When legitimate value `0` is passed, `val || default` silently overrides `0` with `default`; use `??` instead.",
    ),
    Rule(
        rule_id="BC-PY-OR-FALSY-TRAP",
        category="BOUNDARY_COERCION",
        severity="MEDIUM",
        langs=("py",),
        pattern=re.compile(
            r"\b(?:count|index|idx|offset|limit|page|port|timeout|delay|price|amount|score|size|length|width|height|retries)\b\s+or\s+"
        ),
        title="`x or default` fallback on numeric variable (`0` / `0.0` treated as falsy)",
        why="When `x == 0`, `x or default` evaluates to `default`; check `if x is not None` explicitly.",
    ),
    Rule(
        rule_id="BC-RS-UNWRAP",
        category="BOUNDARY_COERCION",
        severity="MEDIUM",
        langs=("rs",),
        pattern=re.compile(r"\.(?:unwrap|expect)\s*\("),
        title="Direct `.unwrap()` / `.expect()` panic boundary",
        why="Panics crash the thread/service on unexpected `None`/`Err` edge inputs.",
    ),
]


def iter_source_files(target: Path) -> Iterable[Tuple[Path, str]]:
    if target.is_file():
        lang = EXT_LANG.get(target.suffix.lower())
        if lang:
            yield target, lang
        return

    for root, dirs, files in os.walk(target):
        dirs[:] = [
            d
            for d in dirs
            if d not in IGNORE_DIRS and not d.startswith(".git")
        ]
        for fname in sorted(files):
            fpath = Path(root) / fname
            lang = EXT_LANG.get(fpath.suffix.lower())
            if lang:
                yield fpath, lang


def line_number_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def clean_snippet(raw: str, max_len: int = 120) -> str:
    collapsed = " ".join(line.strip() for line in raw.strip().splitlines())
    if len(collapsed) > max_len:
        return collapsed[: max_len - 3] + "..."
    return collapsed


def scan_file(fpath: Path, lang: str, rel_base: Path) -> List[Finding]:
    try:
        if fpath.stat().st_size > 1_500_000:
            return []
        content = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    rel_path = str(fpath.relative_to(rel_base)) if fpath.is_relative_to(rel_base) else str(fpath)
    lines = content.splitlines()
    findings: List[Finding] = []

    for rule in RULES:
        if lang not in rule.langs:
            continue

        if rule.multiline:
            for match in rule.pattern.finditer(content):
                lineno = line_number_at(content, match.start())
                findings.append(
                    Finding(
                        severity=rule.severity,
                        category=rule.category,
                        rule_id=rule.rule_id,
                        file=rel_path,
                        line=lineno,
                        title=rule.title,
                        snippet=clean_snippet(match.group(0)),
                        why=rule.why,
                    )
                )
        else:
            for idx, line in enumerate(lines, start=1):
                stripped = line.lstrip()
                if stripped.startswith(("#", "//", "*", "/*")):
                    continue
                if rule.pattern.search(line):
                    findings.append(
                        Finding(
                            severity=rule.severity,
                            category=rule.category,
                            rule_id=rule.rule_id,
                            file=rel_path,
                            line=idx,
                            title=rule.title,
                            snippet=clean_snippet(line),
                            why=rule.why,
                        )
                    )
    return findings


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bug-Ray Hazard Radar: scan source files for subtle bug archetypes."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["."],
        help="Files or directories to scan (default: current directory).",
    )
    parser.add_argument(
        "--category",
        choices=[
            "ALL",
            "SILENT_FAILURE",
            "ASYNC_RACE",
            "STATE_MUTATION",
            "RESOURCE_LEAK",
            "BOUNDARY_COERCION",
        ],
        default="ALL",
        help="Filter findings by bug category.",
    )
    parser.add_argument(
        "--severity",
        choices=["ALL", "HIGH", "MEDIUM"],
        default="ALL",
        help="Filter findings by severity.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=40,
        help="Maximum findings to display (default: 40; keeps agent context lean).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    cwd = Path.cwd().resolve()
    all_findings: List[Finding] = []
    scanned_files = 0

    for raw_target in args.paths:
        target = Path(raw_target).resolve()
        if not target.exists():
            print(f"[hazard_radar] Path not found: {raw_target}", file=sys.stderr)
            continue
        for fpath, lang in iter_source_files(target):
            scanned_files += 1
            all_findings.extend(scan_file(fpath, lang, cwd))

    if args.category != "ALL":
        all_findings = [f for f in all_findings if f.category == args.category]
    if args.severity != "ALL":
        all_findings = [f for f in all_findings if f.severity == args.severity]

    sev_rank = {"HIGH": 0, "MEDIUM": 1}
    all_findings.sort(key=lambda f: (sev_rank.get(f.severity, 9), f.file, f.line))

    total = len(all_findings)
    displayed = all_findings[: max(1, args.limit)]

    if args.json:
        payload = {
            "scanned_files": scanned_files,
            "total_findings": total,
            "displayed_findings": len(displayed),
            "findings": [asdict(f) for f in displayed],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(
        f"=== Bug-Ray Hazard Radar | Scanned: {scanned_files} files | Suspects: {total} (showing {len(displayed)}) ==="
    )
    if not displayed:
        print("No heuristic hazard signatures matched. Proceed to Hotspot X-Ray and call-chain tracing.")
        return 0

    by_cat = {}
    for f in all_findings:
        by_cat[f.category] = by_cat.get(f.category, 0) + 1
    summary_parts = [f"{k}={v}" for k, v in sorted(by_cat.items())]
    print("Distribution: " + ", ".join(summary_parts))
    print("-" * 88)

    for idx, f in enumerate(displayed, start=1):
        print(f"[{idx:02d}] [{f.severity}] [{f.category}] {f.file}:{f.line} ({f.rule_id})")
        print(f"     Suspect : {f.title}")
        print(f"     Code    : {f.snippet}")
        print(f"     Risk    : {f.why}")

    if total > len(displayed):
        print("-" * 88)
        print(
            f"... {total - len(displayed)} more findings omitted. Re-run with a narrower path, --category, or higher --limit."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
