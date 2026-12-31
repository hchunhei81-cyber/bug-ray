#!/usr/bin/env python3
"""
Symbol-Atlas (symbol_atlas.py)
Zero-dependency cross-file symbol, multi-hop call-graph, and shared-state write
indexer powered by Python's built-in `sqlite3` (with FTS5 full-text index when
compiled in stdlib, plus automatic SQL LIKE fallback) and `ast` / lexical parsers.

Database Schema (`.agent-atlas.db`):
  - files(file PRIMARY KEY, mtime_hash TEXT, indexed_at REAL)
  - symbols(id INTEGER PRIMARY KEY, name TEXT, qualified_name TEXT, kind TEXT,
            file TEXT, line INTEGER, end_line INTEGER, signature TEXT, mtime_hash TEXT)
  - edges(id INTEGER PRIMARY KEY, src_symbol TEXT, dst_symbol TEXT,
          edge_type TEXT, file TEXT, line INTEGER)
      * edge_type in ('CALLS', 'WRITES_STATE')
  - symbols_fts (FTS5 virtual table over name, qualified_name, signature, file)

CLI Subcommands:
  - index   <target_dir> [--db .agent-atlas.db] [--json]
  - query   <symbol>     [--db .agent-atlas.db] [--depth 2] [--json]
  - callers <symbol>     [--db .agent-atlas.db] [--depth 3] [--json]
  - callees <symbol>     [--db .agent-atlas.db] [--depth 3] [--json]
  - writers <state_var>  [--db .agent-atlas.db] [--json]
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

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

PY_EXTS = {".py"}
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
}
SUPPORTED_EXTS = PY_EXTS | BRACE_EXTS
DEFAULT_DB = ".agent-atlas.db"


# --- SQLite + FTS5 Schema Management ---


def connect_db(db_path: Path) -> Tuple[sqlite3.Connection, bool]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
            file TEXT PRIMARY KEY,
            mtime_hash TEXT NOT NULL,
            indexed_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS symbols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            qualified_name TEXT NOT NULL,
            kind TEXT NOT NULL,
            file TEXT NOT NULL,
            line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            signature TEXT NOT NULL,
            mtime_hash TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
        CREATE INDEX IF NOT EXISTS idx_symbols_qname ON symbols(qualified_name);
        CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file);

        CREATE TABLE IF NOT EXISTS edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            src_symbol TEXT NOT NULL,
            dst_symbol TEXT NOT NULL,
            edge_type TEXT NOT NULL,
            file TEXT NOT NULL,
            line INTEGER NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src_symbol, edge_type);
        CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst_symbol, edge_type);
        CREATE INDEX IF NOT EXISTS idx_edges_file ON edges(file);
        """
    )

    fts5_enabled = False
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS symbols_fts USING fts5(
                name,
                qualified_name,
                signature,
                file,
                tokenize='unicode61'
            );
            """
        )
        fts5_enabled = True
    except sqlite3.OperationalError:
        fts5_enabled = False

    return conn, fts5_enabled


def compute_mtime_hash(fpath: Path) -> str:
    st = fpath.stat()
    payload = f"{st.st_mtime_ns}:{st.st_size}".encode("utf-8")
    return hashlib.sha1(payload).hexdigest()[:20]


def iter_code_files(target: Path) -> Iterable[Path]:
    if target.is_file():
        if target.suffix.lower() in SUPPORTED_EXTS:
            yield target
        return
    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
        for fname in sorted(files):
            fp = Path(root) / fname
            if fp.suffix.lower() in SUPPORTED_EXTS:
                yield fp


def norm_rel(fpath: Path, base: Path) -> str:
    try:
        return str(fpath.resolve().relative_to(base.resolve())).replace("\\", "/")
    except ValueError:
        return str(fpath.resolve()).replace("\\", "/")


# --- Python Exact AST Extractor ---


def format_py_signature(node: ast.AST) -> str:
    if isinstance(node, ast.ClassDef):
        bases = [ast.unparse(b) if hasattr(ast, "unparse") else getattr(b, "id", "...") for b in node.bases]
        base_str = f"({', '.join(bases)})" if bases else ""
        return f"class {node.name}{base_str}"

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
        arg_names = [a.arg for a in node.args.posonlyargs + node.args.args]
        if node.args.vararg:
            arg_names.append(f"*{node.args.vararg.arg}")
        arg_names.extend(a.arg for a in node.args.kwonlyargs)
        if node.args.kwarg:
            arg_names.append(f"**{node.args.kwarg.arg}")
        ret = ""
        if node.returns is not None and hasattr(ast, "unparse"):
            try:
                ret = f" -> {ast.unparse(node.returns)}"
            except Exception:
                ret = ""
        return f"{prefix}{node.name}({', '.join(arg_names)}){ret}"

    return getattr(node, "name", "<unknown>")


def extract_callee_name(call_func: ast.AST) -> Optional[str]:
    if isinstance(call_func, ast.Name):
        return call_func.id
    if isinstance(call_func, ast.Attribute):
        return call_func.attr
    return None


def extract_write_targets(target: ast.AST, is_module_level: bool) -> List[str]:
    """Extract state variable names mutated by Assign / AugAssign / AnnAssign or mutating method calls."""
    results: List[str] = []
    if isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            results.extend(extract_write_targets(elt, is_module_level))
        return results

    if isinstance(target, ast.Attribute):
        if isinstance(target.value, ast.Name):
            results.append(f"{target.value.id}.{target.attr}")
            results.append(target.attr)
        else:
            results.append(target.attr)
    elif isinstance(target, ast.Subscript):
        base = target.value
        if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
            results.append(f"{base.value.id}.{base.attr}")
            results.append(base.attr)
        elif isinstance(base, ast.Name):
            results.append(base.id)
    elif isinstance(target, ast.Name) and (is_module_level or target.id.isupper()):
        results.append(target.id)

    return results


MUTATING_METHODS = {"append", "extend", "insert", "pop", "remove", "clear", "update", "add", "discard", "sort", "reverse"}


def parse_python_file(
    fpath: Path, rel_file: str, mtime_hash: str
) -> Tuple[List[Tuple[str, str, str, str, int, int, str, str]], List[Tuple[str, str, str, str, int]]]:
    symbols: List[Tuple[str, str, str, str, int, int, str, str]] = []
    edges: List[Tuple[str, str, str, str, int]] = []

    try:
        if fpath.stat().st_size > 1_500_000:
            return symbols, edges
        source = fpath.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(fpath))
    except (OSError, SyntaxError):
        return symbols, edges

    def walk_scope(node: ast.AST, scope_qname: str, current_fn: Optional[str], class_prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                qname = f"{class_prefix}{child.name}"
                sig = format_py_signature(child)
                end_ln = getattr(child, "end_lineno", child.lineno)
                symbols.append(
                    (child.name, qname, "class", rel_file, child.lineno, end_ln, sig, mtime_hash)
                )
                walk_scope(child, qname, current_fn=None, class_prefix=f"{qname}.")
                continue

            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "method" if class_prefix else ("async_function" if isinstance(child, ast.AsyncFunctionDef) else "function")
                qname = f"{class_prefix}{child.name}"
                sig = format_py_signature(child)
                end_ln = getattr(child, "end_lineno", child.lineno)
                symbols.append(
                    (child.name, qname, kind, rel_file, child.lineno, end_ln, sig, mtime_hash)
                )
                walk_scope(child, qname, current_fn=qname, class_prefix="")
                continue

            # Inspect statements/expressions inside current scope for CALLS and WRITES_STATE
            active_src = current_fn or f"<module:{rel_file}>"
            is_mod = current_fn is None

            if isinstance(child, ast.Call):
                callee = extract_callee_name(child.func)
                if callee:
                    edges.append((active_src, callee, "CALLS", rel_file, getattr(child, "lineno", 1)))
                # Detect in-place container mutation (`self.cache.add(...)`, `self.items.append(...)`)
                if isinstance(child.func, ast.Attribute) and child.func.attr in MUTATING_METHODS:
                    owner = child.func.value
                    if isinstance(owner, ast.Attribute) and isinstance(owner.value, ast.Name):
                        edges.append((active_src, f"{owner.value.id}.{owner.attr}", "WRITES_STATE", rel_file, child.lineno))
                        edges.append((active_src, owner.attr, "WRITES_STATE", rel_file, child.lineno))
                    elif isinstance(owner, ast.Name):
                        edges.append((active_src, owner.id, "WRITES_STATE", rel_file, child.lineno))

            elif isinstance(child, ast.Assign):
                for tgt in child.targets:
                    for wname in extract_write_targets(tgt, is_mod):
                        edges.append((active_src, wname, "WRITES_STATE", rel_file, child.lineno))
            elif isinstance(child, ast.AugAssign):
                for wname in extract_write_targets(child.target, is_mod):
                    edges.append((active_src, wname, "WRITES_STATE", rel_file, child.lineno))
            elif isinstance(child, ast.AnnAssign) and child.value is not None:
                for wname in extract_write_targets(child.target, is_mod):
                    edges.append((active_src, wname, "WRITES_STATE", rel_file, child.lineno))
            elif isinstance(child, (ast.Global, ast.Nonlocal)):
                for gname in child.names:
                    edges.append((active_src, gname, "WRITES_STATE", rel_file, child.lineno))

            walk_scope(child, scope_qname, current_fn=current_fn, class_prefix=class_prefix)

    walk_scope(tree, f"<module:{rel_file}>", current_fn=None)
    return symbols, edges


# --- Multi-Language Brace Parser (Rust, TypeScript/JavaScript, Go, C/C++) ---

BRACE_CLASS_RE = re.compile(
    r"^\s*(?:export\s+)?(?:pub\s+)?(?:abstract\s+)?(?:class|struct|interface|enum|trait)\s+([A-Za-z_$][\w$]*)"
)
BRACE_FN_PATTERNS = [
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)\s*[<(]"),
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*[(<]"),
    re.compile(
        r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
    ),
    re.compile(
        r"^\s*(?:(?:public|private|protected|static|async|inline|virtual|override)\s+)*(?:[A-Za-z_][\w:<>*&\s]*\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*(?:const\s*)?(?:->\s*[^{]+|:\s*[^{=]+)?\{"
    ),
]
BRACE_KEYWORDS = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "match",
    "select",
    "return",
    "sizeof",
    "typeof",
    "delete",
    "new",
    "else",
}
CALL_TOKEN_RE = re.compile(r"(?:([A-Za-z_$][\w$]*)\s*\.)?\b([A-Za-z_$][\w$]*)\s*\(")
STATE_WRITE_RE = re.compile(
    r"\b((?:this|self|state|store|cache)\.[A-Za-z_$][\w$]*|[A-Z][A-Z0-9_]{2,})\s*(?:[+\-*/%&|^]?=(?!=)|\.(?:push|splice|sort|set|clear|delete)\s*\()"
)
STRIP_COMMENTS_STR = re.compile(
    r"//.*$|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"
)


def parse_brace_file(
    fpath: Path, rel_file: str, mtime_hash: str
) -> Tuple[List[Tuple[str, str, str, str, int, int, str, str]], List[Tuple[str, str, str, str, int]]]:
    symbols: List[Tuple[str, str, str, str, int, int, str, str]] = []
    edges: List[Tuple[str, str, str, str, int]] = []

    try:
        if fpath.stat().st_size > 1_500_000:
            return symbols, edges
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return symbols, edges

    n = len(lines)
    i = 0
    while i < n:
        raw_line = lines[i]
        cls_m = BRACE_CLASS_RE.match(raw_line)
        if cls_m:
            cname = cls_m.group(1)
            symbols.append((cname, cname, "type", rel_file, i + 1, i + 1, raw_line.strip()[:120], mtime_hash))

        fn_name: Optional[str] = None
        for pat in BRACE_FN_PATTERNS:
            m = pat.match(raw_line)
            if m and m.group(1) not in BRACE_KEYWORDS:
                fn_name = m.group(1)
                break

        if not fn_name:
            i += 1
            continue

        opened = False
        j = i
        while j < min(n, i + 5):
            cleaned = STRIP_COMMENTS_STR.sub("", lines[j])
            if "{" in cleaned:
                opened = True
                break
            if ";" in cleaned:
                break
            j += 1

        if not opened:
            i += 1
            continue

        start_ln = i + 1
        sig = raw_line.strip().rstrip("{").strip()[:120]
        brace_depth = 0
        k = i
        while k < n:
            cleaned = STRIP_COMMENTS_STR.sub("", lines[k])
            if k > i:
                for cm in CALL_TOKEN_RE.finditer(cleaned):
                    callee = cm.group(2)
                    if callee not in BRACE_KEYWORDS and callee != fn_name:
                        edges.append((fn_name, callee, "CALLS", rel_file, k + 1))
                for wm in STATE_WRITE_RE.finditer(cleaned):
                    full_var = wm.group(1)
                    edges.append((fn_name, full_var, "WRITES_STATE", rel_file, k + 1))
                    if "." in full_var:
                        edges.append((fn_name, full_var.split(".", 1)[1], "WRITES_STATE", rel_file, k + 1))

            for ch in cleaned:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth -= 1

            if brace_depth <= 0 and k >= j:
                break
            k += 1

        end_ln = min(n, k + 1)
        symbols.append((fn_name, fn_name, "function", rel_file, start_ln, end_ln, sig, mtime_hash))
        i = k + 1

    return symbols, edges


# --- Indexing & Query Operations ---


def index_directory(target: Path, db_path: Path) -> Dict[str, object]:
    t0 = time.perf_counter()
    conn, fts5_enabled = connect_db(db_path)
    base_dir = target if target.is_dir() else target.parent

    existing_hashes: Dict[str, str] = {
        row["file"]: row["mtime_hash"]
        for row in conn.execute("SELECT file, mtime_hash FROM files").fetchall()
    }

    seen_files: Set[str] = set()
    updated_files = 0
    skipped_unchanged = 0
    new_symbols_count = 0
    new_edges_count = 0

    with conn:
        for fpath in iter_code_files(target):
            if fpath.resolve() == db_path.resolve():
                continue
            rel_f = norm_rel(fpath, base_dir)
            seen_files.add(rel_f)
            mhash = compute_mtime_hash(fpath)

            if existing_hashes.get(rel_f) == mhash:
                skipped_unchanged += 1
                continue

            # Purge stale rows for modified file
            conn.execute("DELETE FROM symbols WHERE file = ?", (rel_f,))
            conn.execute("DELETE FROM edges WHERE file = ?", (rel_f,))
            if fts5_enabled:
                conn.execute("DELETE FROM symbols_fts WHERE file = ?", (rel_f,))

            if fpath.suffix.lower() in PY_EXTS:
                syms, edgs = parse_python_file(fpath, rel_f, mhash)
            else:
                syms, edgs = parse_brace_file(fpath, rel_f, mhash)

            if syms:
                conn.executemany(
                    """
                    INSERT INTO symbols (name, qualified_name, kind, file, line, end_line, signature, mtime_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    syms,
                )
                if fts5_enabled:
                    conn.executemany(
                        "INSERT INTO symbols_fts (name, qualified_name, signature, file) VALUES (?, ?, ?, ?)",
                        [(s[0], s[1], s[6], s[3]) for s in syms],
                    )
            if edgs:
                # Deduplicate identical edges within same file/line
                uniq_edges = sorted(set(edgs))
                conn.executemany(
                    "INSERT INTO edges (src_symbol, dst_symbol, edge_type, file, line) VALUES (?, ?, ?, ?, ?)",
                    uniq_edges,
                )
                new_edges_count += len(uniq_edges)

            conn.execute(
                "INSERT OR REPLACE INTO files (file, mtime_hash, indexed_at) VALUES (?, ?, ?)",
                (rel_f, mhash, time.time()),
            )
            updated_files += 1
            new_symbols_count += len(syms)

        # Prune deleted files when indexing a directory root
        if target.is_dir():
            deleted = set(existing_hashes.keys()) - seen_files
            for del_f in deleted:
                conn.execute("DELETE FROM files WHERE file = ?", (del_f,))
                conn.execute("DELETE FROM symbols WHERE file = ?", (del_f,))
                conn.execute("DELETE FROM edges WHERE file = ?", (del_f,))
                if fts5_enabled:
                    conn.execute("DELETE FROM symbols_fts WHERE file = ?", (del_f,))

    tot_syms = conn.execute("SELECT COUNT(*) AS c FROM symbols").fetchone()["c"]
    tot_edges = conn.execute("SELECT COUNT(*) AS c FROM edges").fetchone()["c"]
    tot_files = conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"]
    conn.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "db_path": str(db_path),
        "fts5_enabled": fts5_enabled,
        "elapsed_ms": elapsed_ms,
        "total_indexed_files": tot_files,
        "updated_files": updated_files,
        "skipped_unchanged_files": skipped_unchanged,
        "total_symbols": tot_syms,
        "total_edges": tot_edges,
    }


def lookup_definitions(conn: sqlite3.Connection, fts5_enabled: bool, symbol: str) -> Tuple[List[Dict[str, object]], List[Dict[str, object]]]:
    exact_rows = conn.execute(
        """
        SELECT name, qualified_name, kind, file, line, end_line, signature
        FROM symbols
        WHERE name = ? OR qualified_name = ? OR qualified_name LIKE ?
        ORDER BY file, line
        """,
        (symbol, symbol, f"%.{symbol}"),
    ).fetchall()
    exact = [dict(r) for r in exact_rows]

    fuzzy: List[Dict[str, object]] = []
    if not exact:
        if fts5_enabled:
            safe_tok = re.sub(r"[^A-Za-z0-9_]", " ", symbol).strip()
            if safe_tok:
                fts_q = " OR ".join(f"{t}*" for t in safe_tok.split())
                rows = conn.execute(
                    """
                    SELECT s.name, s.qualified_name, s.kind, s.file, s.line, s.end_line, s.signature
                    FROM symbols_fts f
                    JOIN symbols s ON s.qualified_name = f.qualified_name AND s.file = f.file AND s.line = s.line
                    WHERE symbols_fts MATCH ?
                    GROUP BY s.file, s.line, s.qualified_name
                    LIMIT 15
                    """,
                    (fts_q,),
                ).fetchall()
                fuzzy = [dict(r) for r in rows]
        if not fuzzy:
            rows = conn.execute(
                """
                SELECT name, qualified_name, kind, file, line, end_line, signature
                FROM symbols
                WHERE name LIKE ? OR qualified_name LIKE ?
                ORDER BY file, line
                LIMIT 15
                """,
                (f"%{symbol}%", f"%{symbol}%"),
            ).fetchall()
            fuzzy = [dict(r) for r in rows]

    return exact, fuzzy


def build_caller_tree(conn: sqlite3.Connection, symbol: str, max_depth: int) -> List[Dict[str, object]]:
    """BFS/tree traversal up `CALLS` edges up to `max_depth` hops."""
    visited: Set[str] = {symbol}

    def expand(target_sym: str, depth: int) -> List[Dict[str, object]]:
        if depth > max_depth:
            return []
        short_name = target_sym.split(".")[-1]
        rows = conn.execute(
            """
            SELECT DISTINCT src_symbol, dst_symbol, file, line
            FROM edges
            WHERE edge_type = 'CALLS' AND (dst_symbol = ? OR dst_symbol = ?)
            ORDER BY file, line
            """,
            (target_sym, short_name),
        ).fetchall()

        nodes: List[Dict[str, object]] = []
        for r in rows:
            caller = r["src_symbol"]
            node: Dict[str, object] = {
                "caller": caller,
                "calls": r["dst_symbol"],
                "file": r["file"],
                "line": r["line"],
                "hop": depth,
                "upstream": [],
            }
            if caller not in visited and not caller.startswith("<module:"):
                visited.add(caller)
                node["upstream"] = expand(caller, depth + 1)
            nodes.append(node)
        return nodes

    return expand(symbol, 1)


def build_callee_tree(conn: sqlite3.Connection, symbol: str, max_depth: int) -> List[Dict[str, object]]:
    """Tree traversal down `CALLS` edges up to `max_depth` hops."""
    visited: Set[str] = {symbol}

    def expand(src_sym: str, depth: int) -> List[Dict[str, object]]:
        if depth > max_depth:
            return []
        rows = conn.execute(
            """
            SELECT DISTINCT src_symbol, dst_symbol, file, line
            FROM edges
            WHERE edge_type = 'CALLS'
              AND (src_symbol = ? OR src_symbol LIKE ?)
            ORDER BY file, line
            """,
            (src_sym, f"%.{src_sym}"),
        ).fetchall()

        nodes: List[Dict[str, object]] = []
        for r in rows:
            callee = r["dst_symbol"]
            # Check if callee is an indexed internal symbol before expanding deeper
            is_internal = (
                conn.execute(
                    "SELECT 1 FROM symbols WHERE name = ? OR qualified_name = ? LIMIT 1",
                    (callee, callee),
                ).fetchone()
                is not None
            )
            node: Dict[str, object] = {
                "caller": r["src_symbol"],
                "callee": callee,
                "internal": is_internal,
                "file": r["file"],
                "line": r["line"],
                "hop": depth,
                "downstream": [],
            }
            if is_internal and callee not in visited:
                visited.add(callee)
                node["downstream"] = expand(callee, depth + 1)
            nodes.append(node)
        return nodes

    return expand(symbol, 1)


def lookup_state_writers(conn: sqlite3.Connection, state_var: str) -> List[Dict[str, object]]:
    short = state_var.split(".")[-1]
    rows = conn.execute(
        """
        SELECT DISTINCT src_symbol, dst_symbol, file, line
        FROM edges
        WHERE edge_type = 'WRITES_STATE'
          AND (dst_symbol = ? OR dst_symbol = ? OR dst_symbol LIKE ?)
        ORDER BY file, line
        """,
        (state_var, f"self.{short}", f"%.{short}"),
    ).fetchall()
    return [dict(r) for r in rows]


def lookup_writes_by_symbol(conn: sqlite3.Connection, symbol: str) -> List[Dict[str, object]]:
    rows = conn.execute(
        """
        SELECT DISTINCT src_symbol, dst_symbol, file, line
        FROM edges
        WHERE edge_type = 'WRITES_STATE'
          AND (src_symbol = ? OR src_symbol LIKE ?)
        ORDER BY file, line
        """,
        (symbol, f"%.{symbol}"),
    ).fetchall()
    return [dict(r) for r in rows]


# --- Tree Pretty Printers ---


def print_caller_nodes(nodes: List[Dict[str, object]], indent: str = "  ") -> None:
    for idx, n in enumerate(nodes):
        branch = "└─" if idx == len(nodes) - 1 else "├─"
        print(f"{indent}{branch} [Hop {n['hop']}] {n['caller']}  ({n['file']}:{n['line']})")
        children = n.get("upstream", [])
        if isinstance(children, list) and children:
            next_indent = indent + ("   " if idx == len(nodes) - 1 else "│  ")
            print_caller_nodes(children, next_indent)


def print_callee_nodes(nodes: List[Dict[str, object]], indent: str = "  ") -> None:
    for idx, n in enumerate(nodes):
        branch = "└─" if idx == len(nodes) - 1 else "├─"
        tag = "[internal]" if n.get("internal") else "[ext/builtin]"
        print(f"{indent}{branch} [Hop {n['hop']}] {n['callee']}() {tag}  ({n['file']}:{n['line']})")
        children = n.get("downstream", [])
        if isinstance(children, list) and children:
            next_indent = indent + ("   " if idx == len(nodes) - 1 else "│  ")
            print_callee_nodes(children, next_indent)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Symbol-Atlas: zero-dependency SQLite + FTS5 symbol & multi-hop call-graph engine."
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_idx = sub.add_parser("index", help="Build or incrementally update `.agent-atlas.db` for a directory.")
    p_idx.add_argument("target_dir", nargs="?", default=".", help="Directory or file to index.")
    p_idx.add_argument("--db", default=DEFAULT_DB, help=f"SQLite index path (default: {DEFAULT_DB}).")
    p_idx.add_argument("--json", action="store_true", help="Output JSON.")

    p_qry = sub.add_parser("query", help="360° dossier for a symbol (definitions, callers, callees, state writes).")
    p_qry.add_argument("symbol", help="Symbol or method name to query.")
    p_qry.add_argument("--db", default=DEFAULT_DB, help=f"SQLite index path (default: {DEFAULT_DB}).")
    p_qry.add_argument("--depth", type=int, default=3, help="Call-tree depth (default: 3).")
    p_qry.add_argument("--json", action="store_true", help="Output JSON.")

    p_up = sub.add_parser("callers", help="Multi-hop upstream callers tree for a symbol.")
    p_up.add_argument("symbol", help="Target function/method name.")
    p_up.add_argument("--db", default=DEFAULT_DB, help=f"SQLite index path (default: {DEFAULT_DB}).")
    p_up.add_argument("--depth", type=int, default=3, help="Max upstream hops (default: 3).")
    p_up.add_argument("--json", action="store_true", help="Output JSON.")

    p_dn = sub.add_parser("callees", help="Multi-hop downstream callees tree for a symbol.")
    p_dn.add_argument("symbol", help="Source function/method name.")
    p_dn.add_argument("--db", default=DEFAULT_DB, help=f"SQLite index path (default: {DEFAULT_DB}).")
    p_dn.add_argument("--depth", type=int, default=3, help="Max downstream hops (default: 3).")
    p_dn.add_argument("--json", action="store_true", help="Output JSON.")

    p_wr = sub.add_parser("writers", help="Find every function mutating a shared attribute/state variable.")
    p_wr.add_argument("var", help="Variable or attribute name (e.g. `active_quote` or `self.token`).")
    p_wr.add_argument("--db", default=DEFAULT_DB, help=f"SQLite index path (default: {DEFAULT_DB}).")
    p_wr.add_argument("--json", action="store_true", help="Output JSON.")

    args = parser.parse_args(argv)
    db_path = Path(args.db).resolve()

    if args.subcommand == "index":
        target = Path(args.target_dir).resolve()
        if not target.exists():
            msg = f"Target directory not found: {args.target_dir}"
            if args.json:
                print(json.dumps({"error": msg}, indent=2))
            else:
                print(f"[symbol_atlas] ERROR: {msg}", file=sys.stderr)
            return 1
        stats = index_directory(target, db_path)
        if args.json:
            print(json.dumps(stats, indent=2, ensure_ascii=False))
        else:
            print(
                f"=== Symbol-Atlas Index Ready ({stats['elapsed_ms']} ms) | FTS5: {stats['fts5_enabled']} ==="
            )
            print(
                f"Files  : total={stats['total_indexed_files']} (updated={stats['updated_files']}, cached_skip={stats['skipped_unchanged_files']})"
            )
            print(f"Graph  : symbols={stats['total_symbols']} | edges={stats['total_edges']} | db={stats['db_path']}")
        return 0

    if not db_path.exists():
        msg = f"Atlas DB not found at {db_path}. Run `symbol_atlas.py index <dir> --db {args.db}` first."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"[symbol_atlas] ERROR: {msg}", file=sys.stderr)
        return 1

    conn, fts5_enabled = connect_db(db_path)
    try:
        if args.subcommand == "callers":
            tree = build_caller_tree(conn, args.symbol, max(1, args.depth))
            if args.json:
                print(json.dumps({"symbol": args.symbol, "depth": args.depth, "callers": tree}, indent=2))
            else:
                print(f"=== Upstream Callers of `{args.symbol}` (max {args.depth} hops) ===")
                if not tree:
                    print("  (no indexed callers found)")
                else:
                    print_caller_nodes(tree)
            return 0

        if args.subcommand == "callees":
            tree = build_callee_tree(conn, args.symbol, max(1, args.depth))
            if args.json:
                print(json.dumps({"symbol": args.symbol, "depth": args.depth, "callees": tree}, indent=2))
            else:
                print(f"=== Downstream Callees of `{args.symbol}` (max {args.depth} hops) ===")
                if not tree:
                    print("  (no indexed callees found)")
                else:
                    print_callee_nodes(tree)
            return 0

        if args.subcommand == "writers":
            writers = lookup_state_writers(conn, args.var)
            if args.json:
                print(json.dumps({"state_var": args.var, "writers": writers}, indent=2))
            else:
                print(f"=== Shared-State Writers Mutating `{args.var}` ({len(writers)} sites) ===")
                if not writers:
                    print("  (no state mutation sites recorded)")
                for w in writers:
                    print(f"  - {w['src_symbol']} -> writes `{w['dst_symbol']}` at {w['file']}:{w['line']}")
            return 0

        if args.subcommand == "query":
            exact, fuzzy = lookup_definitions(conn, fts5_enabled, args.symbol)
            callers = build_caller_tree(conn, args.symbol, max(1, args.depth))
            callees = build_callee_tree(conn, args.symbol, max(1, args.depth))
            mutations_by_sym = lookup_writes_by_symbol(conn, args.symbol)
            writers_of_sym = lookup_state_writers(conn, args.symbol)

            if args.json:
                print(
                    json.dumps(
                        {
                            "symbol": args.symbol,
                            "definitions": exact,
                            "fuzzy_matches": fuzzy,
                            "callers": callers,
                            "callees": callees,
                            "state_mutated_by_symbol": mutations_by_sym,
                            "writers_to_symbol": writers_of_sym,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
                return 0

            print(f"=== Symbol-Atlas 360° Dossier: `{args.symbol}` ===")
            if exact:
                print("Definitions:")
                for d in exact:
                    print(f"  - [{d['kind']}] {d['qualified_name']} @ {d['file']}:{d['line']}-{d['end_line']} :: `{d['signature']}`")
            elif fuzzy:
                print("Exact definition not found; FTS5 / fuzzy candidates:")
                for d in fuzzy:
                    print(f"  ~ [{d['kind']}] {d['qualified_name']} @ {d['file']}:{d['line']}-{d['end_line']}")
            else:
                print("Definitions: (none indexed)")

            print("Upstream Callers:")
            if callers:
                print_caller_nodes(callers)
            else:
                print("  (none)")

            print("Downstream Callees:")
            if callees:
                print_callee_nodes(callees)
            else:
                print("  (none)")

            if mutations_by_sym:
                print("State Mutated Inside Symbol:")
                for m in mutations_by_sym:
                    print(f"  - writes `{m['dst_symbol']}` @ {m['file']}:{m['line']}")
            if writers_of_sym:
                print(f"Functions Writing State `{args.symbol}`:")
                for w in writers_of_sym:
                    print(f"  - {w['src_symbol']} writes `{w['dst_symbol']}` @ {w['file']}:{w['line']}")
            return 0
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
