#!/usr/bin/env python3
"""
Bug-Ray Hotspot X-Ray (hotspot_xray.py)
Zero-dependency complexity, deep-nesting, async yield-point, and state-density
locator. Uses Python's stdlib `ast` for exact Python analysis and a lightweight
brace/indent structural parser for JS/TS, Go, Rust, and Java/Kotlin.

Purpose for lightweight models:
Instead of skimming random files or guessing where a bug lives, run this script
first to rank the highest-risk functions by composite Cognitive Hazard Score:
  score = cyclomatic + (max_nesting * 2.5) + (async_yields * 2.0) + (early_exits * 0.8)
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
from typing import Iterable, List, Optional, Tuple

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

BRACE_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt"}
SUPPORTED_EXTS = {".py"} | BRACE_EXTS


@dataclass
class FunctionHotspot:
    file: str
    name: str
    start_line: int
    end_line: int
    lines: int
    cyclomatic: int
    max_nesting: int
    async_yields: int
    try_catches: int
    early_exits: int
    hazard_score: float
    tags: List[str]


def compute_score_and_tags(
    lines: int,
    cyclomatic: int,
    max_nesting: int,
    async_yields: int,
    try_catches: int,
    early_exits: int,
) -> Tuple[float, List[str]]:
    score = (
        cyclomatic * 1.2
        + max_nesting * 2.8
        + async_yields * 2.2
        + try_catches * 1.5
        + early_exits * 0.7
        + (lines / 40.0)
    )
    tags: List[str] = []
    if max_nesting >= 4:
        tags.append(f"DEEP_NESTING({max_nesting})")
    if cyclomatic >= 10:
        tags.append(f"HIGH_BRANCHING({cyclomatic})")
    if async_yields >= 2:
        tags.append(f"MULTI_AWAIT_TEAR_RISK({async_yields})")
    if async_yields >= 1 and try_catches == 0:
        tags.append("UNPROTECTED_ASYNC")
    if early_exits >= 4:
        tags.append(f"FRAGMENTED_EXITS({early_exits})")
    if lines >= 80:
        tags.append(f"LONG_FN({lines}L)")
    return round(score, 1), tags


# --- Python Exact AST Analyzer ---

NESTING_NODES_PY = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Match,
)

BRANCH_NODES_PY = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.comprehension,
    ast.match_case,
)


def analyze_python_function(
    node: ast.AST, rel_path: str, prefix: str = ""
) -> List[FunctionHotspot]:
    results: List[FunctionHotspot] = []
    fn_name = f"{prefix}{getattr(node, 'name', '<anon>')}"
    start_line = getattr(node, "lineno", 1)
    end_line = getattr(node, "end_lineno", start_line)
    span = max(1, end_line - start_line + 1)

    cyclomatic = 1
    max_nesting = 0
    async_yields = 0
    try_catches = 0
    early_exits = 0

    def walk_body(curr: ast.AST, depth: int) -> None:
        nonlocal cyclomatic, max_nesting, async_yields, try_catches, early_exits

        for child in ast.iter_child_nodes(curr):
            # Do not merge nested function metrics into parent; analyze them separately
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                results.extend(analyze_python_function(child, rel_path, prefix=f"{fn_name}."))
                continue

            next_depth = depth
            if isinstance(child, NESTING_NODES_PY):
                next_depth = depth + 1
                if next_depth > max_nesting:
                    max_nesting = next_depth

            if isinstance(child, BRANCH_NODES_PY):
                cyclomatic += 1
            elif isinstance(child, ast.BoolOp):
                cyclomatic += max(1, len(child.values) - 1)

            if isinstance(child, ast.Await):
                async_yields += 1
            if isinstance(child, ast.Try):
                try_catches += 1
            if isinstance(child, (ast.Return, ast.Raise)):
                early_exits += 1

            walk_body(child, next_depth)

    walk_body(node, 0)
    score, tags = compute_score_and_tags(
        span, cyclomatic, max_nesting, async_yields, try_catches, early_exits
    )
    results.insert(
        0,
        FunctionHotspot(
            file=rel_path,
            name=fn_name,
            start_line=start_line,
            end_line=end_line,
            lines=span,
            cyclomatic=cyclomatic,
            max_nesting=max_nesting,
            async_yields=async_yields,
            try_catches=try_catches,
            early_exits=early_exits,
            hazard_score=score,
            tags=tags,
        ),
    )
    return results


def analyze_python_file(fpath: Path, rel_path: str) -> List[FunctionHotspot]:
    try:
        source = fpath.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(fpath))
    except (OSError, SyntaxError):
        return []

    hotspots: List[FunctionHotspot] = []

    def visit_scope(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit_scope(child, prefix=f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                hotspots.extend(analyze_python_function(child, rel_path, prefix=prefix))

    visit_scope(tree)
    return hotspots


# --- Brace-Language Structural Analyzer (JS/TS, Go, Rust, Java/Kotlin) ---

FN_PATTERNS = [
    # Go: func (r *Repo) Name(...) / func Name(...)
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),
    # Rust: pub async fn name(...)
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)"),
    # JS/TS standard function: export async function name(...)
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*[(<]"),
    # JS/TS variable arrow/fn: const name = async (...) => {
    re.compile(
        r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
    ),
    # Class method (TS/JS/Java/Kotlin): public async fetchUser(...) {
    re.compile(
        r"^\s*(?:(?:public|private|protected|static|async|override|suspend|final|synchronized)\s+)*([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*(?::\s*[^{=]+)?\{"
    ),
]

CONTROL_NAMES = {"if", "for", "while", "switch", "catch", "match", "select", "synchronized"}
BRANCH_RE = re.compile(r"\b(?:if|else\s+if|for|while|case|catch)\b|\?\s*[^:?]+\s*:|&&|\|\|")
ASYNC_RE = re.compile(r"\b(?:await|go\s+\w|\.then\()\b|<-")
TRY_RE = re.compile(r"\b(?:try|defer|recover)\b")
EXIT_RE = re.compile(r"\b(?:return|throw|panic!|panic)\b")
STRING_COMMENT_STRIP = re.compile(r"//.*$|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`")


def detect_fn_header(line: str) -> Optional[str]:
    for pat in FN_PATTERNS:
        m = pat.match(line)
        if m:
            name = m.group(1)
            if name not in CONTROL_NAMES:
                return name
    return None


def analyze_brace_file(fpath: Path, rel_path: str) -> List[FunctionHotspot]:
    try:
        if fpath.stat().st_size > 1_500_000:
            return []
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    hotspots: List[FunctionHotspot] = []
    n = len(lines)
    i = 0

    while i < n:
        fn_name = detect_fn_header(lines[i])
        if not fn_name:
            i += 1
            continue

        # Find opening brace within header lines
        brace_depth = 0
        opened = False
        j = i
        while j < min(n, i + 6):
            cleaned = STRING_COMMENT_STRIP.sub("", lines[j])
            if "{" in cleaned:
                opened = True
                break
            if ";" in cleaned:
                break
            j += 1

        if not opened:
            i += 1
            continue

        start_line = i + 1
        cyclomatic = 1
        max_nesting = 0
        async_yields = 0
        try_catches = 0
        early_exits = 0

        k = i
        while k < n:
            cleaned = STRING_COMMENT_STRIP.sub("", lines[k])
            if k > i:
                cyclomatic += len(BRANCH_RE.findall(cleaned))
                async_yields += len(ASYNC_RE.findall(cleaned))
                try_catches += len(TRY_RE.findall(cleaned))
                early_exits += len(EXIT_RE.findall(cleaned))
            else:
                async_yields += len(ASYNC_RE.findall(cleaned))

            for ch in cleaned:
                if ch == "{":
                    brace_depth += 1
                    inner_nesting = max(0, brace_depth - 1)
                    if inner_nesting > max_nesting:
                        max_nesting = inner_nesting
                elif ch == "}":
                    brace_depth -= 1

            if opened and brace_depth <= 0 and k >= j:
                break
            k += 1

        end_line = min(n, k + 1)
        span = max(1, end_line - start_line + 1)
        score, tags = compute_score_and_tags(
            span, cyclomatic, max_nesting, async_yields, try_catches, early_exits
        )
        hotspots.append(
            FunctionHotspot(
                file=rel_path,
                name=fn_name,
                start_line=start_line,
                end_line=end_line,
                lines=span,
                cyclomatic=cyclomatic,
                max_nesting=max_nesting,
                async_yields=async_yields,
                try_catches=try_catches,
                early_exits=early_exits,
                hazard_score=score,
                tags=tags,
            )
        )
        i = k + 1

    return hotspots


def iter_files(target: Path) -> Iterable[Path]:
    if target.is_file():
        if target.suffix.lower() in SUPPORTED_EXTS:
            yield target
        return
    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS and not d.startswith(".git")]
        for fname in sorted(files):
            fpath = Path(root) / fname
            if fpath.suffix.lower() in SUPPORTED_EXTS:
                yield fpath


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bug-Ray Hotspot X-Ray: rank functions by cyclomatic complexity, nesting depth, and async tear risk."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["."],
        help="Files or directories to analyze (default: current directory).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="Number of top risk functions to return (default: 15).",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=8.0,
        help="Minimum hazard score threshold (default: 8.0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    args = parser.parse_args(argv)

    cwd = Path.cwd().resolve()
    hotspots: List[FunctionHotspot] = []
    scanned_files = 0

    for raw_target in args.paths:
        target = Path(raw_target).resolve()
        if not target.exists():
            print(f"[hotspot_xray] Path not found: {raw_target}", file=sys.stderr)
            continue
        for fpath in iter_files(target):
            scanned_files += 1
            rel_path = str(fpath.relative_to(cwd)) if fpath.is_relative_to(cwd) else str(fpath)
            if fpath.suffix.lower() == ".py":
                hotspots.extend(analyze_python_file(fpath, rel_path))
            else:
                hotspots.extend(analyze_brace_file(fpath, rel_path))

    filtered = [h for h in hotspots if h.hazard_score >= args.min_score]
    filtered.sort(key=lambda h: (-h.hazard_score, -h.max_nesting, -h.cyclomatic, h.file, h.start_line))
    top_items = filtered[: max(1, args.top)]

    if args.json:
        print(
            json.dumps(
                {
                    "scanned_files": scanned_files,
                    "total_functions": len(hotspots),
                    "qualifying_hotspots": len(filtered),
                    "hotspots": [asdict(h) for h in top_items],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(
        f"=== Bug-Ray Hotspot X-Ray | Files: {scanned_files} | Functions: {len(hotspots)} | Hotspots (>={args.min_score}): {len(filtered)} ==="
    )
    if not top_items:
        print("No high-complexity hotspots exceeded threshold. Lower --min-score (e.g. --min-score 0) to inspect all functions.")
        return 0

    print("-" * 96)
    for rank, h in enumerate(top_items, start=1):
        tag_str = " ".join(f"[{t}]" for t in h.tags) if h.tags else "[MODERATE]"
        print(
            f"#{rank:02d} Score={h.hazard_score:5.1f} | {h.file}:{h.start_line}-{h.end_line} :: {h.name}()"
        )
        print(
            f"    Metrics: lines={h.lines}, branches(CC)={h.cyclomatic}, max_nesting={h.max_nesting}, async_yields={h.async_yields}, try/defer={h.try_catches}, exits={h.early_exits}"
        )
        print(f"    Signals: {tag_str}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
