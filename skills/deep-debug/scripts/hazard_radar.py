#!/usr/bin/env python3
"""
Deep-Debug Hazard Radar (hazard_radar.py)
Zero-dependency hybrid scanner combining:
  1. Exact Python `ast` analysis (mutable default args, bare/swallowed except,
     orphan `asyncio.create_task` / `ensure_future` without reference binding,
     shallow `.copy()` followed by nested mutation, check-then-await TOCTOU,
     falsy `x or default` numeric traps).
  2. Multi-language structural regex analysis across Rust, TypeScript/JavaScript,
     Go, and C/C++ (`.unwrap()`, `unsafe`, cross-`await` state writes, empty
     `catch {}`, `||` falsy coercion, `forEach(async ...)`, uncleaned
     `setInterval` / locks, unchecked `malloc`/`strcpy`).

Every finding maps directly to one of the Six Deep-Bug Axes in `deep-debug/SKILL.md`.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Pattern, Set, Tuple

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "target",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".mypy_cache",
    "vendor",
    "coverage",
}

EXT_TO_LANG = {
    ".py": "py",
    ".js": "js",
    ".jsx": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".rs": "rs",
    ".go": "go",
    ".c": "c",
    ".cc": "c",
    ".cpp": "c",
    ".h": "c",
    ".hpp": "c",
}

NUMERIC_OR_BOUNDARY_NAMES = {
    "count",
    "index",
    "idx",
    "offset",
    "limit",
    "page",
    "port",
    "timeout",
    "delay",
    "ttl",
    "price",
    "amount",
    "discount",
    "balance",
    "quota",
    "score",
    "size",
    "retries",
    "retry",
    "threshold",
    "weight",
}


@dataclass
class HazardFinding:
    severity: str  # HIGH | MED
    axis: str      # Axis 1..6
    rule_id: str
    file: str
    line: int
    title: str
    snippet: str
    explanation: str


@dataclass(frozen=True)
class RegexRule:
    rule_id: str
    severity: str
    axis: str
    langs: Tuple[str, ...]
    pattern: Pattern[str]
    title: str
    explanation: str
    multiline: bool = False


REGEX_RULES: List[RegexRule] = [
    # --- Rust ---
    RegexRule(
        rule_id="RS-UNWRAP-EXPECT",
        severity="MED",
        axis="Axis 4: Boundary & Coercion",
        langs=("rs",),
        pattern=re.compile(r"\.(?:unwrap|expect)\s*\("),
        title="Direct `.unwrap()` / `.expect()` panic site",
        explanation="Panics crash worker threads on unexpected `None` or `Err` boundary inputs.",
    ),
    RegexRule(
        rule_id="RS-UNSAFE-BLOCK",
        severity="HIGH",
        axis="Axis 2: Reference & Ownership",
        langs=("rs",),
        pattern=re.compile(r"\bunsafe\s*(?:\{|fn\b|impl\b|trait\b)"),
        title="`unsafe` memory/FFI invariant boundary",
        explanation="Bypasses borrow checker; verify aliasing, lifetimes, alignment, and panic safety.",
    ),
    RegexRule(
        rule_id="RS-LOCK-ACROSS-AWAIT",
        severity="HIGH",
        axis="Axis 1: Temporal & Concurrency",
        langs=("rs",),
        pattern=re.compile(
            r"\.(?:lock|write|read)\(\)(?:\.unwrap\(\))?;(?:[^\n{}]*\n){0,6}[^\n{}]*\.await\b",
            re.MULTILINE,
        ),
        title="Sync lock guard held across `.await` yield point",
        explanation="Holding `std::sync::MutexGuard`/`RwLockGuard` across `.await` can deadlock executor threads.",
        multiline=True,
    ),
    # --- TypeScript / JavaScript ---
    RegexRule(
        rule_id="JS-ASYNC-FOREACH",
        severity="HIGH",
        axis="Axis 1: Temporal & Concurrency",
        langs=("js",),
        pattern=re.compile(r"\.forEach\(\s*async\b"),
        title="`Array.prototype.forEach(async ...)` unawaited concurrency",
        explanation="`forEach` discards returned Promises; callbacks race concurrently and rejections escape try/catch.",
    ),
    RegexRule(
        rule_id="JS-CROSS-AWAIT-WRITE",
        severity="HIGH",
        axis="Axis 1: Temporal & Concurrency",
        langs=("js",),
        pattern=re.compile(
            r"(?:this|state|store|cache)\.[\w$]+[^\n;]*\n(?:[^\n{}]*\n){0,4}[^\n{}]*\bawait\b(?:[^\n{}]*\n){0,4}[^\n{}]*(?:this|state|store|cache)\.[\w$]+\s*=",
            re.MULTILINE,
        ),
        title="Shared state read/check followed by `await` and state write (TOCTOU / stale overwrite)",
        explanation="Concurrent calls interleave at `await`; slow earlier responses can overwrite newer state.",
        multiline=True,
    ),
    RegexRule(
        rule_id="JS-EMPTY-CATCH",
        severity="HIGH",
        axis="Axis 3: Failure & State Tearing",
        langs=("js",),
        pattern=re.compile(
            r"catch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*\s*|/\*[\s\S]*?\*/\s*)*\}|\.catch\(\s*(?:\(\)|[\w$]+)\s*=>\s*(?:null|undefined|\{\s*\})\s*\)",
            re.MULTILINE,
        ),
        title="Swallowed exception / Promise rejection (`catch {}` or `.catch(() => null)`)",
        explanation="Silently suppresses errors, leaving partial/torn state or masking upstream failures.",
        multiline=True,
    ),
    RegexRule(
        rule_id="JS-FALSY-OR-COERCION",
        severity="MED",
        axis="Axis 4: Boundary & Coercion",
        langs=("js",),
        pattern=re.compile(
            r"\b(?:count|index|idx|offset|limit|page|port|timeout|delay|ttl|price|amount|discount|balance|quota|score|size|retries)\b\s*\|\|\s*[^|]"
        ),
        title="Logical `||` fallback on numeric/offset variable clobbers legitimate `0`",
        explanation="`0 || default` evaluates to `default` (and `\"\" || default` clobbers empty string); use `??`.",
    ),
    RegexRule(
        rule_id="JS-UNCLEANED-TIMER-LISTENER",
        severity="MED",
        axis="Axis 5: Resource Lifecycle",
        langs=("js",),
        pattern=re.compile(r"\b(?:setInterval|addEventListener)\s*\("),
        title="`setInterval` / `addEventListener` allocation — verify teardown path",
        explanation="Missing `clearInterval` / `removeEventListener` / `AbortSignal` leaks closures across lifecycle cycles.",
    ),
    RegexRule(
        rule_id="JS-INPLACE-ARRAY-MUTATION",
        severity="MED",
        axis="Axis 2: Reference & Ownership",
        langs=("js",),
        pattern=re.compile(r"\b(?:props|state|cache|items|data)[\w$.[\]]*\.(?:sort|reverse|splice)\s*\("),
        title="In-place `.sort()` / `.reverse()` / `.splice()` on shared array reference",
        explanation="Mutates underlying array in-place, poisoning caches or breaking immutable UI diffing.",
    ),
    # --- Go ---
    RegexRule(
        rule_id="GO-DEFER-IN-LOOP",
        severity="HIGH",
        axis="Axis 5: Resource Lifecycle",
        langs=("go",),
        pattern=re.compile(r"for\s+[^{]+\{\s*(?:[^\n]*\n){0,10}[^\n]*\bdefer\s+", re.MULTILINE),
        title="`defer` inside `for` loop",
        explanation="Deferred cleanup runs on function exit rather than iteration exit, holding locks or leaking FDs.",
        multiline=True,
    ),
    RegexRule(
        rule_id="GO-IGNORED-ERR",
        severity="HIGH",
        axis="Axis 3: Failure & State Tearing",
        langs=("go",),
        pattern=re.compile(r"^\s*(?:[\w,\s]+,\s*)?_\s*:?=\s*[\w.]+\([^)]*\)", re.MULTILINE),
        title="Discarded return value (`_ = fn()` / `v, _ := fn()`)",
        explanation="Verify whether an `error` or `CancelFunc` is silently ignored.",
    ),
    # --- C / C++ ---
    RegexRule(
        rule_id="C-UNSAFE-STR-MEM",
        severity="HIGH",
        axis="Axis 4: Boundary & Coercion",
        langs=("c",),
        pattern=re.compile(r"\b(?:strcpy|strcat|sprintf|gets)\s*\("),
        title="Unbounded C buffer write (`strcpy` / `strcat` / `sprintf` / `gets`)",
        explanation="No destination bounds check; risks stack/heap buffer overflow on long inputs.",
    ),
    RegexRule(
        rule_id="C-RAW-ALLOC-LOCK",
        severity="MED",
        axis="Axis 5: Resource Lifecycle",
        langs=("c",),
        pattern=re.compile(r"\b(?:malloc|calloc|realloc|pthread_mutex_lock)\s*\("),
        title="Manual heap allocation / mutex lock — verify NULL check and error-path release",
        explanation="Early `return`/`goto` before `free()` or `pthread_mutex_unlock()` causes memory leaks or deadlocks.",
    ),
]


CUSTOM_RULES_FILENAME = "custom_rules.json"


def load_custom_regex_rules(custom_json_path: Optional[Path] = None) -> List[RegexRule]:
    """Hot-load evolved rules from `custom_rules.json` (populated by `skill-evolver`) without editing core code."""
    cpath = custom_json_path or (Path(__file__).resolve().parent / CUSTOM_RULES_FILENAME)
    if not cpath.exists():
        return []
    try:
        payload = json.loads(cpath.read_text(encoding="utf-8"))
        entries = payload.get("rules", payload) if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            return []
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[hazard_radar] WARNING: Failed to parse {cpath}: {exc}", file=sys.stderr)
        return []

    loaded: List[RegexRule] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        try:
            flags = re.MULTILINE if item.get("multiline") else 0
            compiled = re.compile(str(item["pattern"]), flags)
            langs = tuple(str(x).lower() for x in item.get("langs", ["py", "js", "rs", "go", "c"]))
            loaded.append(
                RegexRule(
                    rule_id=str(item["rule_id"]),
                    severity=str(item.get("severity", "HIGH")).upper(),
                    axis=str(item.get("axis", "Axis 3: Failure & State Tearing")),
                    langs=langs,
                    pattern=compiled,
                    title=str(item["title"]),
                    explanation=str(item.get("explanation", "Custom evolved hazard rule.")),
                    multiline=bool(item.get("multiline", False)),
                )
            )
        except (KeyError, re.error) as exc:
            print(f"[hazard_radar] WARNING: Skipping invalid custom rule in {cpath}: {exc}", file=sys.stderr)
    return loaded


def collapse_snippet(lines: List[str], lineno: int, span: int = 1, max_chars: int = 115) -> str:
    start = max(0, lineno - 1)
    end = min(len(lines), start + max(1, span))
    joined = " ".join(s.strip() for s in lines[start:end])
    return joined[: max_chars - 3] + "..." if len(joined) > max_chars else joined


# --- Python Exact AST Hazard Scanner ---


def is_mutable_default_node(node: ast.AST) -> bool:
    if isinstance(node, (ast.List, ast.Dict, ast.Set)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in {"list", "dict", "set", "defaultdict", "deque"}:
            return True
    return False


def is_swallowed_handler_body(body: List[ast.stmt]) -> bool:
    meaningful = [
        stmt
        for stmt in body
        if not (
            isinstance(stmt, ast.Expr)
            and isinstance(getattr(stmt, "value", None), ast.Constant)
            and isinstance(getattr(stmt.value, "value", None), str)
        )
    ]
    if not meaningful:
        return True
    if len(meaningful) == 1:
        only = meaningful[0]
        if isinstance(only, ast.Pass):
            return True
        if (
            isinstance(only, ast.Expr)
            and isinstance(only.value, ast.Constant)
            and only.value.value is Ellipsis
        ):
            return True
        if isinstance(only, ast.Return) and (
            only.value is None
            or (isinstance(only.value, ast.Constant) and only.value.value in {None, False})
        ):
            return True
    return False


def extract_state_attrs(node: ast.AST) -> Set[str]:
    """Collect `self.x` / `cls.x` or subscripted cache/state names referenced in a node."""
    names: Set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name):
            if sub.value.id in {"self", "cls", "state", "store", "cache"}:
                names.add(f"{sub.value.id}.{sub.attr}")
        elif isinstance(sub, ast.Name) and any(
            tok in sub.id.lower() for tok in ("cache", "lock", "state", "pending", "seq", "token")
        ):
            names.add(sub.id)
    return names


def contains_await(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.Await) for sub in ast.walk(node))


def scan_python_ast(fpath: Path, rel_path: str) -> List[HazardFinding]:
    try:
        if fpath.stat().st_size > 1_500_000:
            return []
        source = fpath.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(fpath))
    except (OSError, SyntaxError):
        return []

    lines = source.splitlines()
    findings: List[HazardFinding] = []

    for node in ast.walk(tree):
        # 1. Mutable default arguments
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            all_defaults = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None
            ]
            for d in all_defaults:
                if is_mutable_default_node(d):
                    lineno = getattr(d, "lineno", node.lineno)
                    findings.append(
                        HazardFinding(
                            severity="HIGH",
                            axis="Axis 2: Reference & Ownership",
                            rule_id="PY-AST-MUTABLE-DEFAULT",
                            file=rel_path,
                            line=lineno,
                            title=f"Mutable default argument in `{node.name}()`",
                            snippet=collapse_snippet(lines, node.lineno),
                            explanation="Default container is instantiated once at import time and shared across calls.",
                        )
                    )
                    break

            # 2. Check-then-await / cross-await state tearing inside async functions
            if isinstance(node, ast.AsyncFunctionDef):
                shallow_vars: Set[str] = set()
                pre_await_writes: List[Tuple[int, str]] = []
                seen_await_after_write = False

                for stmt in node.body:
                    # Detect `if self.x ...:` body containing `await` + write
                    if isinstance(stmt, ast.If) and contains_await(stmt):
                        cond_attrs = extract_state_attrs(stmt.test)
                        if cond_attrs:
                            findings.append(
                                HazardFinding(
                                    severity="HIGH",
                                    axis="Axis 1: Temporal & Concurrency",
                                    rule_id="PY-AST-TOCTOU-AWAIT",
                                    file=rel_path,
                                    line=stmt.lineno,
                                    title=f"Check-then-`await` on `{sorted(cond_attrs)[0]}` in `{node.name}()`",
                                    snippet=collapse_snippet(lines, stmt.lineno, span=2),
                                    explanation="Precondition checked before `await` can become stale while coroutine yields.",
                                )
                            )

                    # Detect unprotected state mutation before an `await` without try/rollback
                    if isinstance(stmt, (ast.Assign, ast.AugAssign)) and not contains_await(stmt):
                        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                        for tgt in targets:
                            attrs = extract_state_attrs(tgt)
                            for a in attrs:
                                pre_await_writes.append((stmt.lineno, a))
                    elif contains_await(stmt) and pre_await_writes and not seen_await_after_write:
                        seen_await_after_write = True
                        write_line, write_attr = pre_await_writes[0]
                        findings.append(
                            HazardFinding(
                                severity="HIGH",
                                axis="Axis 3: Failure & State Tearing",
                                rule_id="PY-AST-CROSS-AWAIT-TEAR",
                                file=rel_path,
                                line=stmt.lineno,
                                title=f"Shared state `{write_attr}` mutated (L{write_line}) before `await` yield",
                                snippet=collapse_snippet(lines, write_line, span=min(3, stmt.lineno - write_line + 1)),
                                explanation="If `await` raises/cancels or interleaves with another call, shared state is left torn or overwritten out of order.",
                            )
                        )

                # Track shallow `.copy()` / `dict()` / `list()` inside function
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assign) and len(sub.targets) == 1 and isinstance(sub.targets[0], ast.Name):
                        val = sub.value
                        is_shallow = (
                            isinstance(val, ast.Call)
                            and (
                                (isinstance(val.func, ast.Attribute) and val.func.attr == "copy" and not val.args)
                                or (isinstance(val.func, ast.Name) and val.func.id in {"dict", "list"})
                            )
                        )
                        if is_shallow:
                            shallow_vars.add(sub.targets[0].id)
                            findings.append(
                                HazardFinding(
                                    severity="MED",
                                    axis="Axis 2: Reference & Ownership",
                                    rule_id="PY-AST-SHALLOW-COPY",
                                    file=rel_path,
                                    line=sub.lineno,
                                    title=f"Shallow copy assigned to `{sub.targets[0].id}` in `{node.name}()`",
                                    snippet=collapse_snippet(lines, sub.lineno),
                                    explanation="Shallow copy still aliases nested lists/dicts; mutating nested fields poisons source/cache.",
                                )
                            )
        # Also check shallow copy in synchronous functions
        if isinstance(node, ast.FunctionDef):
            for sub in ast.iter_child_nodes(node):
                for inner in ast.walk(sub):
                    if isinstance(inner, ast.Assign) and len(inner.targets) == 1 and isinstance(inner.targets[0], ast.Name):
                        val = inner.value
                        if isinstance(val, ast.Call) and (
                            (isinstance(val.func, ast.Attribute) and val.func.attr == "copy" and not val.args)
                            or (isinstance(val.func, ast.Name) and val.func.id in {"dict", "list"} and len(val.args) == 1)
                        ):
                            findings.append(
                                HazardFinding(
                                    severity="MED",
                                    axis="Axis 2: Reference & Ownership",
                                    rule_id="PY-AST-SHALLOW-COPY",
                                    file=rel_path,
                                    line=inner.lineno,
                                    title=f"Shallow copy assigned to `{inner.targets[0].id}` in `{node.name}()`",
                                    snippet=collapse_snippet(lines, inner.lineno),
                                    explanation="Shallow copy still aliases nested lists/dicts; mutating nested fields poisons source/cache.",
                                )
                            )

        # 3. Bare `except:` or swallowed `except ...: pass / return None`
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append(
                    HazardFinding(
                        severity="HIGH",
                        axis="Axis 3: Failure & State Tearing",
                        rule_id="PY-AST-BARE-EXCEPT",
                        file=rel_path,
                        line=node.lineno,
                        title="Bare `except:` clause catches `BaseException` / cancellation",
                        snippet=collapse_snippet(lines, node.lineno, span=2),
                        explanation="Catches `asyncio.CancelledError`, `KeyboardInterrupt`, and `SystemExit`, breaking shutdown and hiding bugs.",
                    )
                )
            elif is_swallowed_handler_body(node.body):
                findings.append(
                    HazardFinding(
                        severity="HIGH",
                        axis="Axis 3: Failure & State Tearing",
                        rule_id="PY-AST-SWALLOWED-EXCEPT",
                        file=rel_path,
                        line=node.lineno,
                        title="Swallowed exception (`except ...: pass / return None`)",
                        snippet=collapse_snippet(lines, node.lineno, span=2),
                        explanation="Silently suppresses runtime exceptions and leaves partially mutated state intact.",
                    )
                )

        # 4. Orphan `asyncio.create_task()` / `ensure_future()` as standalone Expr (unassigned!)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            fn_name = ""
            if isinstance(call.func, ast.Attribute):
                fn_name = call.func.attr
            elif isinstance(call.func, ast.Name):
                fn_name = call.func.id
            if fn_name in {"create_task", "ensure_future"}:
                findings.append(
                    HazardFinding(
                        severity="HIGH",
                        axis="Axis 5: Resource Lifecycle",
                        rule_id="PY-AST-ORPHAN-TASK",
                        file=rel_path,
                        line=node.lineno,
                        title=f"Unassigned `{fn_name}(...)` orphan background task",
                        snippet=collapse_snippet(lines, node.lineno),
                        explanation="Event loop holds only a weak reference to tasks; GC can destroy unreferenced tasks mid-await and drop exceptions.",
                    )
                )

        # 5. Falsy `x or default` on numeric/string boundary identifiers
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and len(node.values) >= 2:
            first = node.values[0]
            var_name = ""
            if isinstance(first, ast.Name):
                var_name = first.id
            elif isinstance(first, ast.Attribute):
                var_name = first.attr
            elif (
                isinstance(first, ast.Call)
                and isinstance(first.func, ast.Attribute)
                and first.func.attr == "get"
                and first.args
                and isinstance(first.args[0], ast.Constant)
                and isinstance(first.args[0].value, str)
            ):
                var_name = first.args[0].value

            lowered = var_name.lower()
            if lowered and (
                lowered in NUMERIC_OR_BOUNDARY_NAMES
                or any(tok in lowered for tok in ("timeout", "offset", "limit", "price", "amount", "discount", "count", "port", "ttl", "prefix", "label"))
            ):
                findings.append(
                    HazardFinding(
                        severity="HIGH",
                        axis="Axis 4: Boundary & Coercion",
                        rule_id="PY-AST-FALSY-OR-TRAP",
                        file=rel_path,
                        line=node.lineno,
                        title=f"Falsy `or` fallback on `{var_name}` swallows valid `0` / `\"\"`",
                        snippet=collapse_snippet(lines, node.lineno),
                        explanation="In Python `0 or default` and `\"\" or default` evaluate to `default`; test `is not None` explicitly.",
                    )
                )

    return findings


def scan_regex_file(
    fpath: Path,
    lang: str,
    rel_path: str,
    extra_rules: Optional[List[RegexRule]] = None,
    only_extra: bool = False,
) -> List[HazardFinding]:
    try:
        if fpath.stat().st_size > 1_500_000:
            return []
        content = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    lines = content.splitlines()
    findings: List[HazardFinding] = []
    active_rules = list(extra_rules or []) if only_extra else (REGEX_RULES + list(extra_rules or []))

    for rule in active_rules:
        if lang not in rule.langs:
            continue
        if rule.multiline:
            for m in rule.pattern.finditer(content):
                lineno = content.count("\n", 0, m.start()) + 1
                raw_snip = " ".join(s.strip() for s in m.group(0).splitlines())
                snip = raw_snip[:112] + "..." if len(raw_snip) > 115 else raw_snip
                findings.append(
                    HazardFinding(
                        severity=rule.severity,
                        axis=rule.axis,
                        rule_id=rule.rule_id,
                        file=rel_path,
                        line=lineno,
                        title=rule.title,
                        snippet=snip,
                        explanation=rule.explanation,
                    )
                )
        else:
            for idx, line in enumerate(lines, start=1):
                stripped = line.lstrip()
                if stripped.startswith(("#", "//", "/*", "*")):
                    continue
                if rule.pattern.search(line):
                    findings.append(
                        HazardFinding(
                            severity=rule.severity,
                            axis=rule.axis,
                            rule_id=rule.rule_id,
                            file=rel_path,
                            line=idx,
                            title=rule.title,
                            snippet=collapse_snippet(lines, idx),
                            explanation=rule.explanation,
                        )
                    )
    return findings


def iter_source_files(target: Path) -> Iterable[Tuple[Path, str]]:
    if target.is_file():
        lang = EXT_TO_LANG.get(target.suffix.lower())
        if lang:
            yield target, lang
        return

    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
        for fname in sorted(files):
            fpath = Path(root) / fname
            lang = EXT_TO_LANG.get(fpath.suffix.lower())
            if lang:
                yield fpath, lang


def format_rel_path(fpath: Path, base: Path) -> str:
    try:
        return str(fpath.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(fpath)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hazard Radar: AST + multi-language scanner for high-risk bug primitives."
    )
    parser.add_argument("target_path", nargs="?", default=".", help="Target file or directory to scan.")
    parser.add_argument("--limit", type=int, default=30, help="Max findings to display (default: 30).")
    parser.add_argument(
        "--custom-rules",
        default=None,
        help="Optional path to custom_rules.json (defaults to <script_dir>/custom_rules.json if present).",
    )
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    target = Path(args.target_path).resolve()
    if not target.exists():
        err_msg = f"Target path does not exist: {args.target_path}"
        if args.json:
            print(json.dumps({"error": err_msg, "findings": []}, indent=2))
        else:
            print(f"[hazard_radar] ERROR: {err_msg}", file=sys.stderr)
        return 1

    custom_path = Path(args.custom_rules).resolve() if args.custom_rules else None
    custom_rules = load_custom_regex_rules(custom_path)

    cwd = Path.cwd().resolve()
    scanned_files = 0
    findings: List[HazardFinding] = []

    for fpath, lang in iter_source_files(target):
        scanned_files += 1
        rel_display = format_rel_path(fpath, cwd)
        if lang == "py":
            findings.extend(scan_python_ast(fpath, rel_display))
            if custom_rules:
                findings.extend(scan_regex_file(fpath, lang, rel_display, extra_rules=custom_rules, only_extra=True))
        else:
            findings.extend(scan_regex_file(fpath, lang, rel_display, extra_rules=custom_rules))

    # Deduplicate identical (file, line, rule_id)
    seen: Set[Tuple[str, int, str]] = set()
    unique_findings: List[HazardFinding] = []
    for f in findings:
        key = (f.file, f.line, f.rule_id)
        if key not in seen:
            seen.add(key)
            unique_findings.append(f)

    sev_order = {"HIGH": 0, "MED": 1}
    unique_findings.sort(key=lambda f: (sev_order.get(f.severity, 9), f.file, f.line, f.rule_id))
    displayed = unique_findings[: max(1, args.limit)]

    axis_counts = {}
    for f in unique_findings:
        axis_counts[f.axis] = axis_counts.get(f.axis, 0) + 1

    if args.json:
        payload = {
            "target": str(target),
            "scanned_files": scanned_files,
            "total_findings": len(unique_findings),
            "displayed_findings": len(displayed),
            "axis_summary": axis_counts,
            "findings": [asdict(f) for f in displayed],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(
        f"=== Deep-Debug Hazard Radar | Files: {scanned_files} | Findings: {len(unique_findings)} (showing {len(displayed)}) ==="
    )
    if not displayed:
        print("No high-risk primitives matched. Proceed to Phase 2 upstream/downstream call-chain tracing.")
        return 0

    axis_line = ", ".join(f"{k.split(':')[0]}={v}" for k, v in sorted(axis_counts.items()))
    print(f"Six-Axis Hit Summary: {axis_line}")
    print("-" * 100)
    for idx, f in enumerate(displayed, start=1):
        print(f"[{idx:02d}] [{f.severity:<4}] [{f.axis}] {f.file}:{f.line} ({f.rule_id})")
        print(f"     Hazard : {f.title}")
        print(f"     Code   : {f.snippet}")
        print(f"     Why    : {f.explanation}")

    if len(unique_findings) > len(displayed):
        print("-" * 100)
        print(
            f"... {len(unique_findings) - len(displayed)} additional findings truncated (pass --limit {len(unique_findings)} to view all)."
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
