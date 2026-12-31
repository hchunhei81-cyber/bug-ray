#!/usr/bin/env python3
"""
Deep-Debug Hotspot X-Ray (hotspot_xray.py)
Zero-dependency static complexity, deep-nesting, async yield-point, and
30-day Git churn hotspot ranker.

Supported languages:
  - Python (.py) via exact stdlib `ast` + indentation analysis
  - JS/TS (.js, .jsx, .ts, .tsx, .mjs, .cjs), Rust (.rs), Go (.go),
    C/C++ (.c, .cc, .cpp, .h, .hpp), Java/Kotlin (.java, .kt) via structural brace parser
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Counter, Dict, Iterable, List, Optional, Tuple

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

BRACE_EXTS = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".rs",
    ".go",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".java",
    ".kt",
}
SUPPORTED_EXTS = {".py"} | BRACE_EXTS


def collect_git_churn_30d(target: Path) -> Tuple[Optional[Path], Counter[str]]:
    """Return (git_root, Counter of relative file paths modified in last 30 days)."""
    probe_dir = target if target.is_dir() else target.parent
    try:
        root_proc = subprocess.run(
            ["git", "-C", str(probe_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if root_proc.returncode != 0:
            return None, collections.Counter()
        git_root = Path(root_proc.stdout.strip()).resolve()

        log_proc = subprocess.run(
            [
                "git",
                "-C",
                str(git_root),
                "log",
                "--since=30 days ago",
                "--name-only",
                "--pretty=format:",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if log_proc.returncode != 0:
            return git_root, collections.Counter()

        counts: Counter[str] = collections.Counter()
        for raw in log_proc.stdout.splitlines():
            line = raw.strip()
            if line:
                counts[os.path.normpath(line)] += 1
        return git_root, counts
    except (OSError, subprocess.SubprocessError):
        return None, collections.Counter()


def compute_risk_score(
    loc: int,
    cyclomatic: int,
    max_nesting: int,
    async_points: int,
    git_commits_30d: int,
) -> Tuple[float, List[str]]:
    churn_boost = round(math.log2(git_commits_30d + 1) * 3.0, 2) if git_commits_30d > 0 else 0.0
    score = (
        cyclomatic * 1.3
        + max_nesting * 2.8
        + async_points * 2.2
        + (loc / 25.0)
        + churn_boost
    )
    signals: List[str] = []
    if max_nesting >= 4:
        signals.append(f"DEEP_NESTING({max_nesting})")
    if cyclomatic >= 10:
        signals.append(f"HIGH_CC({cyclomatic})")
    if async_points >= 2:
        signals.append(f"ASYNC_YIELD_DENSITY({async_points})")
    if loc >= 70:
        signals.append(f"LONG_FN({loc}L)")
    if git_commits_30d >= 3:
        signals.append(f"HOT_CHURN({git_commits_30d}c/30d)")
    return round(score, 2), signals


# --- Python Exact AST + Indentation Analyzer ---

PY_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
)
if hasattr(ast, "Match"):
    PY_NESTING_NODES = PY_NESTING_NODES + (getattr(ast, "Match"),)

PY_BRANCH_NODES = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.comprehension,
)
if hasattr(ast, "match_case"):
    PY_BRANCH_NODES = PY_BRANCH_NODES + (getattr(ast, "match_case"),)


def analyze_py_function(
    node: ast.AST,
    rel_path: str,
    src_lines: List[str],
    git_commits: int,
    prefix: str = "",
) -> List[Dict[str, object]]:
    items: List[Dict[str, object]] = []
    name = f"{prefix}{getattr(node, 'name', '<anon>')}"
    start_line = getattr(node, "lineno", 1)
    end_line = getattr(node, "end_lineno", start_line)
    loc = max(1, end_line - start_line + 1)

    cyclomatic = 1
    ast_nesting = 0
    async_points = 0

    def walk(curr: ast.AST, depth: int) -> None:
        nonlocal cyclomatic, ast_nesting, async_points
        for child in ast.iter_child_nodes(curr):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                items.extend(
                    analyze_py_function(
                        child, rel_path, src_lines, git_commits, prefix=f"{name}."
                    )
                )
                continue
            next_depth = depth
            if isinstance(child, PY_NESTING_NODES):
                next_depth = depth + 1
                if next_depth > ast_nesting:
                    ast_nesting = next_depth
            if isinstance(child, PY_BRANCH_NODES):
                cyclomatic += 1
            elif isinstance(child, ast.BoolOp):
                cyclomatic += max(1, len(child.values) - 1)
            if isinstance(child, ast.Await):
                async_points += 1
            walk(child, next_depth)

    walk(node, 0)

    # Measure physical indentation levels relative to function header
    base_indent = len(src_lines[start_line - 1]) - len(src_lines[start_line - 1].lstrip(" "))
    max_indent_levels = 0
    for idx in range(start_line, min(len(src_lines), end_line)):
        raw = src_lines[idx]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        expanded = raw.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        rel_levels = max(0, (indent - base_indent) // 4)
        if rel_levels > max_indent_levels:
            max_indent_levels = rel_levels

    effective_nesting = max(ast_nesting, max(0, max_indent_levels - 1))
    score, signals = compute_risk_score(
        loc=loc,
        cyclomatic=cyclomatic,
        max_nesting=effective_nesting,
        async_points=async_points,
        git_commits_30d=git_commits,
    )

    items.insert(
        0,
        {
            "file": rel_path,
            "function": name,
            "start_line": start_line,
            "end_line": end_line,
            "loc": loc,
            "cyclomatic": cyclomatic,
            "max_nesting": effective_nesting,
            "async_points": async_points,
            "git_commits_30d": git_commits,
            "risk_score": score,
            "signals": signals,
        },
    )
    return items


def analyze_python_file(fpath: Path, rel_path: str, git_commits: int) -> List[Dict[str, object]]:
    try:
        source = fpath.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(fpath))
    except (OSError, SyntaxError):
        return []

    src_lines = source.splitlines()
    results: List[Dict[str, object]] = []

    def visit_container(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit_container(child, prefix=f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                results.extend(
                    analyze_py_function(child, rel_path, src_lines, git_commits, prefix=prefix)
                )

    visit_container(tree)
    return results


# --- Brace Languages Analyzer (JS/TS, Rust, Go, C/C++, Java/Kotlin) ---

FN_HEADER_PATTERNS = [
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:extern\s+\"[^\"]+\"\s+)?fn\s+([A-Za-z_]\w*)"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*[(<]"),
    re.compile(
        r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
    ),
    re.compile(
        r"^\s*(?:(?:public|private|protected|static|async|inline|virtual|override|suspend|final|synchronized|constexpr)\s+)*(?:[A-Za-z_][\w:<>*&\s]*\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*(?:const\s*)?(?:->\s*[^{]+|:\s*[^{=]+)?\{"
    ),
]

CONTROL_KEYWORDS = {"if", "for", "while", "switch", "catch", "match", "select", "else", "do", "sizeof"}
STRIP_STR_COMMENTS = re.compile(
    r"//.*$|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"
)
BRANCH_TOKENS = re.compile(r"\b(?:if|else\s+if|for|while|case|catch|match)\b|\?\s*[^:?]+\s*:|&&|\|\|")
ASYNC_TOKENS = re.compile(r"\b(?:await|go\s+\w|tokio::spawn|pthread_create)\b|\.await\b|\.then\(")


def match_brace_fn_name(line: str) -> Optional[str]:
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", "//", "/*", "*")):
        return None
    for pat in FN_HEADER_PATTERNS:
        m = pat.match(line)
        if m:
            candidate = m.group(1)
            if candidate not in CONTROL_KEYWORDS:
                return candidate
    return None


def analyze_brace_file(fpath: Path, rel_path: str, git_commits: int) -> List[Dict[str, object]]:
    try:
        if fpath.stat().st_size > 1_500_000:
            return []
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    results: List[Dict[str, object]] = []
    n = len(lines)
    i = 0

    while i < n:
        fn_name = match_brace_fn_name(lines[i])
        if not fn_name:
            i += 1
            continue

        opened = False
        j = i
        while j < min(n, i + 6):
            cleaned = STRIP_STR_COMMENTS.sub("", lines[j])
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
        brace_depth = 0
        max_nesting = 0
        cyclomatic = 1
        async_points = 0

        k = i
        while k < n:
            cleaned = STRIP_STR_COMMENTS.sub("", lines[k])
            if k > i:
                cyclomatic += len(BRANCH_TOKENS.findall(cleaned))
            async_points += len(ASYNC_TOKENS.findall(cleaned))

            for ch in cleaned:
                if ch == "{":
                    brace_depth += 1
                    nesting = max(0, brace_depth - 1)
                    if nesting > max_nesting:
                        max_nesting = nesting
                elif ch == "}":
                    brace_depth -= 1

            if brace_depth <= 0 and k >= j:
                break
            k += 1

        end_line = min(n, k + 1)
        loc = max(1, end_line - start_line + 1)
        score, signals = compute_risk_score(
            loc=loc,
            cyclomatic=cyclomatic,
            max_nesting=max_nesting,
            async_points=async_points,
            git_commits_30d=git_commits,
        )
        results.append(
            {
                "file": rel_path,
                "function": fn_name,
                "start_line": start_line,
                "end_line": end_line,
                "loc": loc,
                "cyclomatic": cyclomatic,
                "max_nesting": max_nesting,
                "async_points": async_points,
                "git_commits_30d": git_commits,
                "risk_score": score,
                "signals": signals,
            }
        )
        i = k + 1

    return results


def iter_target_files(target: Path) -> Iterable[Path]:
    if target.is_file():
        if target.suffix.lower() in SUPPORTED_EXTS:
            yield target
        return

    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
        for fname in sorted(files):
            fpath = Path(root) / fname
            if fpath.suffix.lower() in SUPPORTED_EXTS:
                yield fpath


def format_rel_path(fpath: Path, base: Path) -> str:
    try:
        return str(fpath.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(fpath)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hotspot X-Ray: rank functions by cyclomatic complexity, nesting depth, LOC, and 30-day Git churn."
    )
    parser.add_argument("target_path", nargs="?", default=".", help="Target file or directory to scan.")
    parser.add_argument("--top", type=int, default=15, help="Maximum hotspots to display (default: 15).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    target = Path(args.target_path).resolve()
    if not target.exists():
        err_msg = f"Target path does not exist: {args.target_path}"
        if args.json:
            print(json.dumps({"error": err_msg, "hotspots": []}, indent=2))
        else:
            print(f"[hotspot_xray] ERROR: {err_msg}", file=sys.stderr)
        return 1

    cwd = Path.cwd().resolve()
    git_root, churn_map = collect_git_churn_30d(target)

    scanned_files = 0
    all_hotspots: List[Dict[str, object]] = []

    for fpath in iter_target_files(target):
        scanned_files += 1
        rel_display = format_rel_path(fpath, cwd)
        git_commits = 0
        if git_root is not None:
            try:
                git_rel = os.path.normpath(str(fpath.resolve().relative_to(git_root)))
                git_commits = churn_map.get(git_rel, 0)
            except ValueError:
                git_commits = 0

        if fpath.suffix.lower() == ".py":
            all_hotspots.extend(analyze_python_file(fpath, rel_display, git_commits))
        else:
            all_hotspots.extend(analyze_brace_file(fpath, rel_display, git_commits))

    all_hotspots.sort(
        key=lambda item: (
            -float(item["risk_score"]),
            -int(item["max_nesting"]),
            -int(item["cyclomatic"]),
            str(item["file"]),
            int(item["start_line"]),
        )
    )
    top_n = all_hotspots[: max(1, args.top)]

    if args.json:
        payload = {
            "target": str(target),
            "git_churn_enabled": git_root is not None,
            "scanned_files": scanned_files,
            "total_functions": len(all_hotspots),
            "hotspots": top_n,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    churn_status = "enabled (30d git log)" if git_root is not None else "unavailable (non-git dir)"
    print(
        f"=== Deep-Debug Hotspot X-Ray | Files: {scanned_files} | Functions: {len(all_hotspots)} | Git Churn: {churn_status} ==="
    )
    if not top_n:
        print("No functions detected in target path.")
        return 0

    header = f"{'Rank':<4} {'Risk':>6} {'LOC':>5} {'CC':>4} {'Nest':>4} {'Async':>5} {'30dGit':>6}  {'Location & Function'}"
    print(header)
    print("-" * 100)
    for idx, h in enumerate(top_n, start=1):
        loc_fn = f"{h['file']}:{h['start_line']}-{h['end_line']} :: {h['function']}()"
        sig_list = h["signals"] if isinstance(h["signals"], list) else []
        sig_str = f"  {' '.join('[' + str(s) + ']' for s in sig_list)}" if sig_list else ""
        print(
            f"#{idx:02d}  {float(h['risk_score']):>6.2f} {int(h['loc']):>5d} {int(h['cyclomatic']):>4d} "
            f"{int(h['max_nesting']):>4d} {int(h['async_points']):>5d} {int(h['git_commits_30d']):>6d}  {loc_fn}{sig_str}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
