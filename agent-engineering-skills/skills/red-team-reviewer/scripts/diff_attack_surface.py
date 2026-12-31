#!/usr/bin/env python3
"""
Red-Team-Reviewer Diff Attack Surface Extractor (diff_attack_surface.py)
Zero-dependency analyzer that parses `git diff` (working tree, `--staged`,
`--base <ref>`, `--diff-file <patch>`, or `--file <source_file>`) to extract:
  - Newly added or modified function/method signatures & external input parameters
  - Added conditional branches (`if`, `match`, `switch`, `catch`, ternary, `||`, `or`)
  - Added async suspension / concurrency points (`await`, `create_task`, `go `, `spawn`, locks)
  - Shared-state & mutation sites (`self.* =`, `this.* =`, `cache[...] =`, `.append()`, `.sort()`, SQL/shell sinks)

Produces a prioritized **Attack Surface Matrix** with concrete hostile attack vectors
ready for 3-round `/tmp` sabotage testing.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@(?:\s+(.*))?$")
DIFF_FILE_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")

FN_SIG_PATTERNS = [
    # Python: def / async def name(params)
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)"),
    # Rust: pub async unsafe fn name(params)
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\(([^)]*)\)"),
    # Go: func (r *T) Name(params)
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(([^)]*)\)"),
    # JS/TS function: export async function name(params)
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\(([^)]*)\)"),
    # JS/TS arrow: const name = async (params) =>
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?\(([^)]*)\)\s*=>"),
    # Class method / C / Java: [modifiers] RetType name(params) {
    re.compile(
        r"^\s*(?:(?:public|private|protected|static|async|inline|virtual|override)\s+)+(?:[A-Za-z_][\w:<>*&\s]*\s+)?([A-Za-z_$][\w$]*)\s*\(([^;)]*)\)\s*(?::\s*[^{=]+)?\{"
    ),
]

CONTROL_NOISE = {"if", "for", "while", "switch", "catch", "match", "return", "sizeof"}
BRANCH_RE = re.compile(r"\b(?:if|elif|else\s+if|switch|match|case|catch|except)\b|\?\s*[^:?]+\s*:|\|\||\bor\b")
ASYNC_YIELD_RE = re.compile(
    r"\b(?:await|create_task|ensure_future|gather|Promise\.all|Promise\.race|setTimeout|setInterval|tokio::spawn|tokio::select!|pthread_create|go\s+func)\b|\.await\b|\.then\("
)
STATE_MUTATION_RE = re.compile(
    r"(?:\b(?:self|cls|this|state|store|cache|global)\.[A-Za-z_$][\w$]*\s*(?:[+\-*/%&|^]?=(?!=)|\[[^\]]+\]\s*=|\.(?:append|extend|update|add|discard|pop|clear|push|splice|sort|set|delete)\s*\())|(?:[A-Za-z_$][\w$]*\[[^\]]+\]\s*=)"
)
DANGEROUS_SINK_RE = re.compile(
    r"\b(?:subprocess\.(?:run|Popen|call)|os\.system|eval|exec|pickle\.loads|yaml\.load|strcpy|strcat|sprintf|memcpy|unsafe|\.unwrap\(\))\b|shell\s*=\s*True"
)


@dataclass
class HunkSurface:
    file: str
    start_line: int
    added_lines_count: int
    enclosing_context: str
    touched_functions: List[Dict[str, object]] = field(default_factory=list)
    external_params: List[str] = field(default_factory=list)
    new_branches: List[Dict[str, object]] = field(default_factory=list)
    async_yield_points: List[Dict[str, object]] = field(default_factory=list)
    state_mutations: List[Dict[str, object]] = field(default_factory=list)
    dangerous_sinks: List[Dict[str, object]] = field(default_factory=list)
    risk_score: float = 0.0
    attack_vectors: List[str] = field(default_factory=list)


def extract_param_names(raw_params: str) -> List[str]:
    params: List[str] = []
    for chunk in raw_params.split(","):
        tok = chunk.strip()
        if not tok or tok in {"self", "cls", "&self", "&mut self", "mut self", "this"}:
            continue
        # Strip default value (`x: int = 0` -> `x: int`)
        tok = tok.split("=", 1)[0].strip()
        # Strip Rust/TS/Py type annotation (`x: Option<i32>` -> `x`)
        if ":" in tok:
            tok = tok.split(":", 1)[0].strip()
        # Strip C/Go parameter name at end (`const char *buf` -> `buf`)
        parts = re.findall(r"[A-Za-z_$][\w$]*", tok)
        if parts:
            pname = parts[-1]
            if pname not in {"self", "cls", "mut", "const", "struct", "unsigned", "int", "char", "void"}:
                params.append(pname)
    return params


def match_signature(line: str) -> Optional[Tuple[str, List[str], str]]:
    for pat in FN_SIG_PATTERNS:
        m = pat.match(line)
        if m:
            fn_name = m.group(1)
            if fn_name in CONTROL_NOISE:
                continue
            params = extract_param_names(m.group(2))
            return fn_name, params, line.strip()[:120]
    return None


def synthesize_attack_vectors(h: HunkSurface) -> Tuple[float, List[str]]:
    score = (
        len(h.touched_functions) * 2.0
        + len(h.external_params) * 1.2
        + len(h.new_branches) * 1.5
        + len(h.async_yield_points) * 3.5
        + len(h.state_mutations) * 2.8
        + len(h.dangerous_sinks) * 4.5
    )
    vectors: List[str] = []

    if h.external_params:
        plist = ", ".join(f"`{p}`" for p in h.external_params[:6])
        vectors.append(
            f"[Boundary & Falsy Injection] Blast {plist} with `0`, `-1`, `\"\"`, `None`/`null`, `[]`, `{{}}`, `NaN`, huge 1MB payload, and UTF-8 multi-byte edge strings."
        )
    if h.async_yield_points and h.state_mutations:
        vectors.append(
            "[Async Race & State Tearing] Fire 20+ concurrent calls (`asyncio.gather` / `Promise.all`) with asymmetric latency across `await` to test TOCTOU double-execution and slow-response stale overwrite."
        )
    elif h.async_yield_points:
        vectors.append(
            "[Cancellation & Timeout Sabotage] Cancel the awaiting task/Promise mid-flight and inject downstream timeout exceptions to verify zero leaked locks/tasks."
        )
    if h.state_mutations:
        vectors.append(
            "[Mid-Flight Rollback & Aliasing] Force an exception right after the first state write to check for half-mutated ('torn') state, and mutate returned containers to test cache reference poisoning."
        )
    if h.new_branches:
        vectors.append(
            "[Off-By-One & Coercion Probe] Target new branch predicates with exact boundary equality (`N-1`, `N`, `N+1`) and falsy values (`0` vs `None`) to expose `or` / `||` clobbering."
        )
    if h.dangerous_sinks:
        sinks_desc = ", ".join({str(s["line"]) + ":" + str(s["token"]) for s in h.dangerous_sinks[:4]})
        vectors.append(
            f"[High-Risk Sink Exploit] Direct dangerous sink(s) ({sinks_desc}) — test command/metacharacter injection, panic/unwrap crash inputs, or memory bounds overflow."
        )
    if not vectors and h.added_lines_count > 0:
        vectors.append(
            "[Contract & Idempotency Probe] Invoke the modified path twice identically within 1ms and assert deterministic output + untouched caller inputs."
        )

    return round(score, 2), vectors


def parse_unified_diff(diff_text: str) -> List[HunkSurface]:
    surfaces: List[HunkSurface] = []
    current_file: Optional[str] = None
    curr_hunk: Optional[HunkSurface] = None
    curr_new_lineno = 0

    def finalize_hunk(h: Optional[HunkSurface]) -> None:
        if h is None or h.added_lines_count == 0:
            return
        h.risk_score, h.attack_vectors = synthesize_attack_vectors(h)
        surfaces.append(h)

    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ "):
            finalize_hunk(curr_hunk)
            curr_hunk = None
            m_file = DIFF_FILE_RE.match(raw_line)
            if m_file:
                fname = m_file.group(1).strip()
                current_file = None if fname == "/dev/null" else fname
            continue

        if raw_line.startswith("--- "):
            continue

        m_hunk = HUNK_HEADER_RE.match(raw_line)
        if m_hunk and current_file is not None:
            finalize_hunk(curr_hunk)
            start_ln = int(m_hunk.group(1))
            ctx = (m_hunk.group(3) or "").strip()
            curr_hunk = HunkSurface(
                file=current_file,
                start_line=start_ln,
                added_lines_count=0,
                enclosing_context=ctx[:100],
            )
            curr_new_lineno = start_ln
            # If git hunk header names enclosing function, seed context signature
            sig_ctx = match_signature(ctx)
            if sig_ctx:
                fn_name, params, sig_str = sig_ctx
                curr_hunk.touched_functions.append({"name": fn_name, "line": start_ln, "signature": sig_str, "source": "enclosing_hunk"})
                for p in params:
                    if p not in curr_hunk.external_params:
                        curr_hunk.external_params.append(p)
            continue

        if curr_hunk is None:
            continue

        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            added = raw_line[1:]
            curr_hunk.added_lines_count += 1
            stripped = added.strip()

            if stripped and not stripped.startswith(("#", "//", "/*", "*")):
                sig = match_signature(added)
                if sig:
                    fn_name, params, sig_str = sig
                    curr_hunk.touched_functions.append(
                        {"name": fn_name, "line": curr_new_lineno, "signature": sig_str, "source": "added_or_modified"}
                    )
                    for p in params:
                        if p not in curr_hunk.external_params:
                            curr_hunk.external_params.append(p)

                if BRANCH_RE.search(added):
                    curr_hunk.new_branches.append({"line": curr_new_lineno, "code": stripped[:110]})

                if ASYNC_YIELD_RE.search(added):
                    curr_hunk.async_yield_points.append({"line": curr_new_lineno, "code": stripped[:110]})

                if STATE_MUTATION_RE.search(added):
                    curr_hunk.state_mutations.append({"line": curr_new_lineno, "code": stripped[:110]})

                m_sink = DANGEROUS_SINK_RE.search(added)
                if m_sink:
                    curr_hunk.dangerous_sinks.append(
                        {"line": curr_new_lineno, "token": m_sink.group(0), "code": stripped[:110]}
                    )

            curr_new_lineno += 1
        elif raw_line.startswith("-") and not raw_line.startswith("---"):
            # Deleted lines do not advance new file line number
            continue
        else:
            curr_new_lineno += 1

    finalize_hunk(curr_hunk)
    surfaces.sort(key=lambda s: (-s.risk_score, s.file, s.start_line))
    return surfaces


def build_synthetic_diff_from_file(fpath: Path, cwd: Path) -> str:
    content = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        rel = str(fpath.resolve().relative_to(cwd)).replace("\\", "/")
    except ValueError:
        rel = fpath.name
    header = [
        f"--- /dev/null",
        f"+++ b/{rel}",
        f"@@ -0,0 +1,{len(content)} @@",
    ]
    body = [f"+{line}" for line in content]
    return "\n".join(header + body)


def collect_diff_text(args: argparse.Namespace) -> Tuple[str, str]:
    cwd = Path.cwd().resolve()
    if args.diff_file:
        dp = Path(args.diff_file).resolve()
        if not dp.exists():
            raise FileNotFoundError(f"Diff file not found: {args.diff_file}")
        return f"diff-file:{args.diff_file}", dp.read_text(encoding="utf-8", errors="replace")

    if args.file:
        fp = Path(args.file).resolve()
        if not fp.exists():
            raise FileNotFoundError(f"Source file not found: {args.file}")
        # Check if git has uncommitted diff for this specific file first; if none or untracked, treat entire file as attack surface
        git_cmd = ["git", "diff", "--unified=3", "HEAD", "--", str(fp)]
        proc = subprocess.run(git_cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return f"git-diff-file:{args.file}", proc.stdout
        return f"full-file-surface:{args.file}", build_synthetic_diff_from_file(fp, cwd)

    if args.staged:
        cmd = ["git", "diff", "--staged", "--unified=3"]
        label = "git diff --staged"
    elif args.base:
        cmd = ["git", "diff", "--unified=3", args.base]
        label = f"git diff {args.base}"
    else:
        # Try `git diff HEAD` first; if repo has no HEAD commit yet, fall back to `git diff`
        probe = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], capture_output=True, text=True, check=False)
        if probe.returncode == 0:
            cmd = ["git", "diff", "--unified=3", "HEAD"]
            label = "git diff HEAD"
        else:
            cmd = ["git", "diff", "--unified=3"]
            label = "git diff (unborn HEAD)"

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"`{' '.join(cmd)}` failed: {proc.stderr.strip()}")
    return label, proc.stdout


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Red-Team Diff Attack Surface Extractor: generate hostile test vectors from git diffs or files."
    )
    parser.add_argument("--staged", action="store_true", help="Analyze staged changes (`git diff --staged`).")
    parser.add_argument("--base", default=None, help="Git base ref/branch to diff against (e.g. `origin/main` or `HEAD~1`).")
    parser.add_argument("--file", default=None, help="Inspect a specific file (uses git diff if modified, else full file surface).")
    parser.add_argument("--diff-file", default=None, help="Read unified diff patch from file path.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    try:
        source_label, diff_text = collect_diff_text(args)
    except Exception as exc:
        if args.json:
            print(json.dumps({"error": str(exc), "surfaces": []}, indent=2))
        else:
            print(f"[diff_attack_surface] ERROR: {exc}", file=sys.stderr)
        return 1

    surfaces = parse_unified_diff(diff_text)

    totals = {
        "hunks": len(surfaces),
        "functions_touched": sum(len(s.touched_functions) for s in surfaces),
        "external_params": sum(len(s.external_params) for s in surfaces),
        "new_branches": sum(len(s.new_branches) for s in surfaces),
        "async_yields": sum(len(s.async_yield_points) for s in surfaces),
        "state_mutations": sum(len(s.state_mutations) for s in surfaces),
        "dangerous_sinks": sum(len(s.dangerous_sinks) for s in surfaces),
    }

    if args.json:
        print(
            json.dumps(
                {
                    "source": source_label,
                    "summary": totals,
                    "surfaces": [asdict(s) for s in surfaces],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(
        f"=== Red-Team Attack Surface Matrix | Source: {source_label} | Hunks: {totals['hunks']} ==="
    )
    print(
        f"Totals: functions={totals['functions_touched']} | params={totals['external_params']} | "
        f"branches={totals['new_branches']} | async_yields={totals['async_yields']} | "
        f"state_writes={totals['state_mutations']} | sinks={totals['dangerous_sinks']}"
    )
    if not surfaces:
        print("No added/modified code hunks detected.")
        return 0

    print("-" * 100)
    for idx, s in enumerate(surfaces, start=1):
        fns = ", ".join(f"{f['name']}@L{f['line']}" for f in s.touched_functions) or (s.enclosing_context or "<top-level>")
        print(f"[Surface #{idx:02d}] Risk={s.risk_score:5.2f} | {s.file}:L{s.start_line} (+{s.added_lines_count} lines) | Scope: {fns}")
        if s.external_params:
            print(f"  Inputs       : {', '.join(s.external_params)}")
        if s.async_yield_points:
            pts = "; ".join(f"L{p['line']}: {p['code']}" for p in s.async_yield_points[:3])
            print(f"  Async Yields : {pts}")
        if s.state_mutations:
            muts = "; ".join(f"L{m['line']}: {m['code']}" for m in s.state_mutations[:3])
            print(f"  State Writes : {muts}")
        if s.dangerous_sinks:
            snks = "; ".join(f"L{d['line']} [{d['token']}]: {d['code']}" for d in s.dangerous_sinks[:3])
            print(f"  Danger Sinks : {snks}")
        print("  Recommended Red-Team Vectors:")
        for vec in s.attack_vectors:
            print(f"    -> {vec}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
