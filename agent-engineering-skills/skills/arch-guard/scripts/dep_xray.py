#!/usr/bin/env python3
"""
Arch-Guard Dependency X-Ray (dep_xray.py)
Zero-dependency multi-language module dependency graph analyzer.

Capabilities:
  - Parses internal file-to-file imports across:
      * Python (.py): `import a.b`, `from .a import b`, `from pkg.mod import c`
      * JS / TS (.js, .jsx, .ts, .tsx, .mjs, .cjs): `import ... from './x'`, `export ... from './x'`, `require('./x')`, `import('./x')`
      * Rust (.rs): `mod foo;`, `use crate::foo::bar;`, `use super::foo;`
      * C / C++ (.c, .cc, .cpp, .h, .hpp): `#include "foo.h"`
  - Runs Tarjan's Strongly Connected Components (SCC) algorithm + elementary cycle
    extraction to detect Circular Dependencies (including self-loops and multi-hop cycles).
  - Ranks High Fan-In Hubs (most depended-upon modules) and High Fan-Out Couplers
    (modules depending on the most internal files) + Instability Index I = FanOut / (FanIn + FanOut).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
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
JS_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
RS_EXTS = {".rs"}
C_EXTS = {".c", ".cc", ".cpp", ".h", ".hpp"}
ALL_EXTS = PY_EXTS | JS_EXTS | RS_EXTS | C_EXTS

JS_IMPORT_RE = re.compile(
    r"""(?:(?:import|export)\s+(?:[^'"]*?\s+from\s+)?|require\s*\(\s*|import\s*\(\s*)['"]([^'"]+)['"]"""
)
RS_MOD_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_]\w*)\s*;", re.MULTILINE)
RS_USE_RE = re.compile(
    r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+((?:crate|super|self)(?:::[A-Za-z_]\w*)+)",
    re.MULTILINE,
)
C_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.MULTILINE)


def iter_project_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        if root.suffix.lower() in ALL_EXTS:
            yield root
        return
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
        for fname in sorted(files):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() in ALL_EXTS:
                yield fpath


def rel_key(fpath: Path, root: Path) -> str:
    return os.path.normpath(str(fpath.resolve().relative_to(root.resolve()))).replace("\\", "/")


# --- Language Import Resolvers ---


def build_python_module_index(files: List[Path], root: Path) -> Dict[str, str]:
    """Map dotted module paths (e.g. `pkg.service`, `service`) to normalized rel_key."""
    index: Dict[str, str] = {}
    for fpath in files:
        if fpath.suffix.lower() != ".py":
            continue
        rkey = rel_key(fpath, root)
        no_ext = rkey[:-3]
        parts = no_ext.split("/")
        if parts[-1] == "__init__":
            pkg_parts = parts[:-1]
            if pkg_parts:
                dotted = ".".join(pkg_parts)
                index[dotted] = rkey
        else:
            dotted = ".".join(parts)
            index[dotted] = rkey
            # Also register suffix paths from immediate subpackages if unambiguous
            if len(parts) >= 2 and parts[0] == "src":
                index.setdefault(".".join(parts[1:]), rkey)
    return index


def resolve_python_imports(
    fpath: Path, rkey: str, root: Path, py_index: Dict[str, str]
) -> Set[str]:
    deps: Set[str] = set()
    try:
        source = fpath.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(fpath))
    except (OSError, SyntaxError):
        return deps

    curr_parts = rkey[:-3].split("/")
    is_pkg_init = curr_parts[-1] == "__init__"
    curr_pkg = curr_parts[:-1] if not is_pkg_init else curr_parts[:-1]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_name = alias.name
                if mod_name in py_index:
                    deps.add(py_index[mod_name])
                else:
                    # Try progressively shorter prefixes (`a.b.c` -> `a.b`)
                    segs = mod_name.split(".")
                    for cut in range(len(segs) - 1, 0, -1):
                        cand = ".".join(segs[:cut])
                        if cand in py_index:
                            deps.add(py_index[cand])
                            break
        elif isinstance(node, ast.ImportFrom):
            base_parts: List[str] = []
            if node.level and node.level > 0:
                ascend = node.level - 1
                if ascend <= len(curr_pkg):
                    base_parts = curr_pkg[: len(curr_pkg) - ascend]
                else:
                    base_parts = []
                if node.module:
                    base_parts = base_parts + node.module.split(".")
            elif node.module:
                base_parts = node.module.split(".")

            base_mod = ".".join(p for p in base_parts if p)
            matched_sub = False
            for alias in node.names:
                if alias.name == "*":
                    continue
                sub_cand = f"{base_mod}.{alias.name}" if base_mod else alias.name
                if sub_cand in py_index:
                    deps.add(py_index[sub_cand])
                    matched_sub = True
            if not matched_sub and base_mod:
                if base_mod in py_index:
                    deps.add(py_index[base_mod])
                else:
                    segs = base_mod.split(".")
                    for cut in range(len(segs) - 1, 0, -1):
                        cand = ".".join(segs[:cut])
                        if cand in py_index:
                            deps.add(py_index[cand])
                            break

    deps.discard(rkey)
    return deps


def resolve_js_target(base_dir: Path, spec: str, root: Path, known_keys: Set[str]) -> Optional[str]:
    if not spec.startswith((".", "@/", "~/")):
        return None
    if spec.startswith(("@/", "~/")):
        rel_spec = spec[2:]
        candidates_base = [root / "src" / rel_spec, root / rel_spec]
    else:
        candidates_base = [(base_dir / spec).resolve()]

    probe_Loaders = [
        "",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        "/index.ts",
        "/index.tsx",
        "/index.js",
        "/index.mjs",
    ]

    for cbase in candidates_base:
        # Handle TypeScript ESM imports referencing `.js` for `.ts` source
        base_str = str(cbase)
        alt_bases = [base_str]
        if base_str.endswith(".js"):
            alt_bases.append(base_str[:-3] + ".ts")
            alt_bases.append(base_str[:-3] + ".tsx")
        for b in alt_bases:
            for suffix in probe_Loaders:
                cand_path = Path(b + suffix)
                try:
                    ckey = os.path.normpath(str(cand_path.resolve().relative_to(root.resolve()))).replace("\\", "/")
                except ValueError:
                    continue
                if ckey in known_keys:
                    return ckey
    return None


def resolve_js_imports(fpath: Path, rkey: str, root: Path, known_keys: Set[str]) -> Set[str]:
    deps: Set[str] = set()
    try:
        content = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return deps

    for m in JS_IMPORT_RE.finditer(content):
        spec = m.group(1).strip()
        resolved = resolve_js_target(fpath.parent, spec, root, known_keys)
        if resolved and resolved != rkey:
            deps.add(resolved)
    return deps


def resolve_rust_imports(fpath: Path, rkey: str, root: Path, known_keys: Set[str]) -> Set[str]:
    deps: Set[str] = set()
    try:
        content = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return deps

    parent_dir = fpath.parent
    crate_src = root / "src" if (root / "src").is_dir() else root

    for m in RS_MOD_RE.finditer(content):
        mod_name = m.group(1)
        for cand in (parent_dir / f"{mod_name}.rs", parent_dir / mod_name / "mod.rs"):
            try:
                ckey = rel_key(cand, root)
                if ckey in known_keys and ckey != rkey:
                    deps.add(ckey)
                    break
            except ValueError:
                continue

    for m in RS_USE_RE.finditer(content):
        chain = m.group(1).split("::")
        head = chain[0]
        rest = chain[1:]
        if head == "crate":
            base = crate_src
        elif head == "super":
            base = parent_dir.parent if fpath.name != "mod.rs" else parent_dir.parent
        else:
            base = parent_dir

        for depth in range(len(rest), 0, -1):
            sub_rel = Path(*rest[:depth])
            for cand in (base / f"{sub_rel}.rs", base / sub_rel / "mod.rs"):
                try:
                    ckey = rel_key(cand, root)
                    if ckey in known_keys and ckey != rkey:
                        deps.add(ckey)
                        break
                except ValueError:
                    continue
            else:
                continue
            break

    return deps


def resolve_c_includes(
    fpath: Path, rkey: str, root: Path, known_keys: Set[str], basename_map: Dict[str, List[str]]
) -> Set[str]:
    deps: Set[str] = set()
    try:
        content = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return deps

    for m in C_INCLUDE_RE.finditer(content):
        inc = m.group(1).strip()
        resolved_key: Optional[str] = None
        for cand in ((fpath.parent / inc).resolve(), (root / inc).resolve(), (root / "include" / inc).resolve()):
            try:
                ckey = os.path.normpath(str(cand.relative_to(root.resolve()))).replace("\\", "/")
                if ckey in known_keys:
                    resolved_key = ckey
                    break
            except ValueError:
                continue

        if resolved_key is None:
            bname = os.path.basename(inc)
            matches = basename_map.get(bname, [])
            if len(matches) == 1:
                resolved_key = matches[0]

        if resolved_key and resolved_key != rkey:
            deps.add(resolved_key)
    return deps


# --- Tarjan SCC + Cycle Extraction ---


def tarjan_scc(graph: Dict[str, Set[str]]) -> List[List[str]]:
    """Return strongly connected components representing circular dependencies."""
    index_counter = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    cyclic_sccs: List[List[str]] = []

    sys.setrecursionlimit(max(5000, len(graph) * 4 + 1000))

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in sorted(graph.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or (len(comp) == 1 and comp[0] in graph.get(comp[0], ())):
                cyclic_sccs.append(sorted(comp))

    for node in sorted(graph.keys()):
        if node not in indices:
            strongconnect(node)

    cyclic_sccs.sort(key=lambda c: (-len(c), c[0]))
    return cyclic_sccs


def extract_representative_cycle(scc: List[str], graph: Dict[str, Set[str]]) -> List[str]:
    """Find a concrete directed cycle path `A -> B -> ... -> A` inside an SCC via DFS."""
    allowed = set(scc)
    start = scc[0]
    visited: Set[str] = set()
    parent: Dict[str, str] = {}

    def dfs(curr: str, path: List[str]) -> Optional[List[str]]:
        visited.add(curr)
        for nxt in sorted(graph.get(curr, ())):
            if nxt not in allowed:
                continue
            if nxt == start and len(path) >= 2:
                return path + [start]
            if nxt in path:
                idx = path.index(nxt)
                return path[idx:] + [nxt]
            if nxt not in visited:
                parent[nxt] = curr
                found = dfs(nxt, path + [nxt])
                if found is not None:
                    return found
        return None

    cycle = dfs(start, [start])
    return cycle if cycle is not None else scc + [scc[0]]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dep X-Ray: analyze internal module imports, circular dependencies (Tarjan SCC), and fan-in/fan-out hubs."
    )
    parser.add_argument("target_path", nargs="?", default=".", help="Target directory or file to analyze.")
    parser.add_argument("--top", type=int, default=10, help="Top hubs to list (default: 10).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    target = Path(args.target_path).resolve()
    if not target.exists():
        err = f"Target path does not exist: {args.target_path}"
        if args.json:
            print(json.dumps({"error": err, "cycles": []}, indent=2))
        else:
            print(f"[dep_xray] ERROR: {err}", file=sys.stderr)
        return 1

    root = target if target.is_dir() else target.parent
    files = list(iter_project_files(target))
    known_keys: Set[str] = {rel_key(f, root) for f in files}
    py_index = build_python_module_index(files, root)

    basename_map: Dict[str, List[str]] = {}
    for k in sorted(known_keys):
        b = os.path.basename(k)
        basename_map.setdefault(b, []).append(k)

    graph: Dict[str, Set[str]] = {k: set() for k in known_keys}

    for fpath in files:
        rkey = rel_key(fpath, root)
        ext = fpath.suffix.lower()
        if ext in PY_EXTS:
            graph[rkey] = resolve_python_imports(fpath, rkey, root, py_index)
        elif ext in JS_EXTS:
            graph[rkey] = resolve_js_imports(fpath, rkey, root, known_keys)
        elif ext in RS_EXTS:
            graph[rkey] = resolve_rust_imports(fpath, rkey, root, known_keys)
        elif ext in C_EXTS:
            graph[rkey] = resolve_c_includes(fpath, rkey, root, known_keys, basename_map)

    fan_out_map: Dict[str, int] = {k: len(v) for k, v in graph.items()}
    fan_in_map: Dict[str, int] = {k: 0 for k in known_keys}
    total_edges = 0
    for src, targets in graph.items():
        for dst in targets:
            if dst in fan_in_map:
                fan_in_map[dst] += 1
                total_edges += 1

    cyclic_sccs = tarjan_scc(graph)
    cycles_detail = [
        {
            "size": len(scc),
            "members": scc,
            "cycle_path": extract_representative_cycle(scc, graph),
        }
        for scc in cyclic_sccs
    ]

    module_metrics: List[Dict[str, object]] = []
    for k in sorted(known_keys):
        fin = fan_in_map[k]
        fout = fan_out_map[k]
        instability = round(fout / (fin + fout), 2) if (fin + fout) > 0 else 0.0
        module_metrics.append(
            {
                "file": k,
                "fan_in": fin,
                "fan_out": fout,
                "instability": instability,
                "imports": sorted(graph[k]),
            }
        )

    top_fan_in = sorted(
        [m for m in module_metrics if int(m["fan_in"]) > 0],
        key=lambda m: (-int(m["fan_in"]), -int(m["fan_out"]), str(m["file"])),
    )[: max(1, args.top)]

    top_fan_out = sorted(
        [m for m in module_metrics if int(m["fan_out"]) > 0],
        key=lambda m: (-int(m["fan_out"]), -int(m["fan_in"]), str(m["file"])),
    )[: max(1, args.top)]

    if args.json:
        payload = {
            "root": str(root),
            "total_modules": len(known_keys),
            "total_edges": total_edges,
            "cycle_count": len(cycles_detail),
            "cycles": cycles_detail,
            "top_fan_in_hubs": top_fan_in,
            "top_fan_out_couplers": top_fan_out,
            "modules": module_metrics,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(
        f"=== Arch-Guard Dependency X-Ray | Modules: {len(known_keys)} | Internal Edges: {total_edges} | Circular SCCs: {len(cycles_detail)} ==="
    )
    print("-" * 96)
    if cycles_detail:
        print(f"[!] CIRCULAR DEPENDENCIES DETECTED ({len(cycles_detail)}):")
        for idx, cyc in enumerate(cycles_detail, start=1):
            chain_str = " -> ".join(cyc["cycle_path"])
            print(f"  Cycle #{idx:02d} ({cyc['size']} modules): {chain_str}")
    else:
        print("[OK] Zero circular dependencies detected (DAG topology clean).")

    print("-" * 96)
    print(f"Top Fan-In Hubs (Highest Blast Radius — Depended Upon Most):")
    if not top_fan_in:
        print("  (none)")
    for m in top_fan_in:
        print(
            f"  Fan-In={int(m['fan_in']):>3d} | Fan-Out={int(m['fan_out']):>3d} | I={float(m['instability']):.2f} | {m['file']}"
        )

    print("-" * 96)
    print(f"Top Fan-Out Couplers (Highest Outgoing Coupling — Split Candidates):")
    if not top_fan_out:
        print("  (none)")
    for m in top_fan_out:
        print(
            f"  Fan-Out={int(m['fan_out']):>3d} | Fan-In={int(m['fan_in']):>3d} | I={float(m['instability']):.2f} | {m['file']}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
