#!/usr/bin/env python3
"""
Safe-Migrator State Machine Tracker (migration_tracker.py)
Zero-dependency CLI state machine managing `.migration_state.json` for large-repo
batched atomic migrations.

Subcommands:
  - init       Scan target directory by regex (or explicit `--files`) and create `.migration_state.json`
  - next-batch Lease the next pending batch, snapshotting file contents for safe rollback even outside Git
  - mark-done  Run verification command (configured or `--verify`) and mark leased batch `done` on exit 0
  - status     Report progress across `pending`, `in_progress`, `done`, and `rolled_back` batches
  - rollback   Revert currently leased batch via `git checkout --` (with snapshot fallback for untracked/non-git files)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional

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

DEFAULT_STATE_FILE = ".migration_state.json"


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state(state_path: Path) -> Dict[str, object]:
    if not state_path.exists():
        raise FileNotFoundError(
            f"Migration state file not found: {state_path}. Run `migration_tracker.py init` first."
        )
    return json.loads(state_path.read_text(encoding="utf-8"))


def save_state(state_path: Path, state: Dict[str, object]) -> None:
    state["updated_at"] = utc_now()
    tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, state_path)


def scan_matching_files(
    target: Path,
    pattern: Optional[str],
    ext_filter: Optional[List[str]],
    state_path: Path,
) -> List[Dict[str, object]]:
    compiled = re.compile(pattern, re.MULTILINE) if pattern else None
    allowed_exts = (
        {e if e.startswith(".") else f".{e}" for e in ext_filter} if ext_filter else None
    )
    cwd = Path.cwd().resolve()
    matched: List[Dict[str, object]] = []

    def inspect_file(fpath: Path) -> None:
        if fpath.resolve() == state_path.resolve():
            return
        if fpath.name.startswith(".migration_state"):
            return
        if allowed_exts and fpath.suffix.lower() not in allowed_exts:
            return
        try:
            st = fpath.stat()
            if st.st_size > 2_000_000:
                return
            raw_bytes = fpath.read_bytes()
            if b"\x00" in raw_bytes[:4096]:
                return
            text = raw_bytes.decode("utf-8", errors="replace")
        except OSError:
            return

        if compiled is not None:
            hits = list(compiled.finditer(text))
            if not hits:
                return
            hit_count = len(hits)
        else:
            hit_count = 1

        try:
            rel = str(fpath.resolve().relative_to(cwd)).replace("\\", "/")
        except ValueError:
            rel = str(fpath.resolve())

        matched.append({"path": rel, "matches": hit_count})

    if target.is_file():
        inspect_file(target)
    else:
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".git")]
            for fname in sorted(files):
                inspect_file(Path(root) / fname)

    matched.sort(key=lambda item: str(item["path"]))
    return matched


def is_git_tracked(file_path: str, cwd: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--error-unmatch", file_path],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def summarize_state(state: Dict[str, object]) -> Dict[str, object]:
    batches = state.get("batches", [])
    counts = {"pending": 0, "in_progress": 0, "done": 0, "rolled_back": 0}
    files_done = 0
    files_total = int(state.get("total_files", 0))
    active_batch_id: Optional[int] = None

    for b in batches if isinstance(batches, list) else []:
        st = str(b.get("status", "pending"))
        counts[st] = counts.get(st, 0) + 1
        if st == "done":
            files_done += len(b.get("files", []))
        elif st == "in_progress":
            active_batch_id = int(b["batch_id"])

    pct = round((files_done / files_total) * 100.0, 1) if files_total > 0 else 100.0
    return {
        "goal": state.get("goal", ""),
        "pattern": state.get("pattern", ""),
        "total_files": files_total,
        "files_done": files_done,
        "progress_pct": pct,
        "total_batches": len(batches) if isinstance(batches, list) else 0,
        "active_batch_id": active_batch_id,
        "batch_counts": counts,
        "verify_cmd": state.get("verify_cmd"),
    }


def cmd_init(args: argparse.Namespace, state_path: Path) -> int:
    if state_path.exists() and not args.force:
        msg = f"State file already exists at {state_path}. Pass --force to overwrite."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"[migration_tracker] ERROR: {msg}", file=sys.stderr)
        return 1

    if args.files:
        file_entries = [{"path": f, "matches": 1} for f in args.files]
    else:
        target = Path(args.target).resolve()
        if not target.exists():
            msg = f"Target path does not exist: {args.target}"
            if args.json:
                print(json.dumps({"error": msg}, indent=2))
            else:
                print(f"[migration_tracker] ERROR: {msg}", file=sys.stderr)
            return 1
        exts = [e.strip() for e in args.ext.split(",") if e.strip()] if args.ext else None
        file_entries = scan_matching_files(target, args.pattern, exts, state_path)

    batch_size = max(1, args.batch_size)
    batches: List[Dict[str, object]] = []
    for idx in range(0, len(file_entries), batch_size):
        chunk = file_entries[idx : idx + batch_size]
        batches.append(
            {
                "batch_id": (idx // batch_size) + 1,
                "status": "pending",
                "files": [c["path"] for c in chunk],
                "match_counts": {c["path"]: c["matches"] for c in chunk},
                "leased_at": None,
                "completed_at": None,
                "verify_exit_code": None,
                "verify_output": None,
                "rollback_reason": None,
                "snapshots": {},
            }
        )

    state: Dict[str, object] = {
        "version": 1,
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "goal": args.goal or f"Migrate pattern `{args.pattern or 'explicit-files'}`",
        "target": args.target,
        "pattern": args.pattern,
        "batch_size": batch_size,
        "verify_cmd": args.verify_cmd,
        "total_files": len(file_entries),
        "batches": batches,
    }
    save_state(state_path, state)
    summary = summarize_state(state)

    if args.json:
        print(json.dumps({"action": "init", "state_file": str(state_path), "summary": summary, "batches": batches}, indent=2))
        return 0

    print(
        f"=== Safe-Migrator Initialized | Files: {len(file_entries)} | Batches: {len(batches)} (size <= {batch_size}) ==="
    )
    print(f"State File : {state_path}")
    print(f"Verify Gate: {args.verify_cmd or '(none configured — pass --verify on mark-done)'}")
    for b in batches[:10]:
        print(f"  Batch #{b['batch_id']:02d} [{b['status']}]: {', '.join(b['files'])}")
    if len(batches) > 10:
        print(f"  ... and {len(batches) - 10} more batches.")
    return 0


def cmd_next_batch(args: argparse.Namespace, state_path: Path) -> int:
    state = load_state(state_path)
    batches: List[Dict[str, object]] = state["batches"]  # type: ignore[assignment]
    cwd = Path.cwd().resolve()

    # If a batch is already in_progress, return it idempotently instead of double-leasing
    for b in batches:
        if b["status"] == "in_progress":
            if args.json:
                print(json.dumps({"action": "next-batch", "already_leased": True, "batch": _public_batch(b)}, indent=2))
            else:
                print(f"[Safe-Migrator] Batch #{b['batch_id']} is ALREADY in_progress — finish or rollback before leasing next:")
                for f in b["files"]:
                    print(f"  - {f}")
            return 0

    target_batch: Optional[Dict[str, object]] = None
    for b in batches:
        if b["status"] == "pending":
            target_batch = b
            break

    if target_batch is None:
        summary = summarize_state(state)
        if args.json:
            print(json.dumps({"action": "next-batch", "batch": None, "complete": True, "summary": summary}, indent=2))
        else:
            print("[Safe-Migrator] No pending batches remaining! Migration queue exhausted.")
        return 0

    # Capture pre-edit snapshots so `rollback` works reliably even for untracked/non-git files
    snapshots: Dict[str, Optional[str]] = {}
    for rel_f in target_batch["files"]:
        fp = (cwd / rel_f).resolve()
        if fp.exists():
            snapshots[rel_f] = fp.read_text(encoding="utf-8", errors="replace")
        else:
            snapshots[rel_f] = None

    target_batch["status"] = "in_progress"
    target_batch["leased_at"] = utc_now()
    target_batch["snapshots"] = snapshots
    save_state(state_path, state)

    if args.json:
        print(json.dumps({"action": "next-batch", "already_leased": False, "batch": _public_batch(target_batch)}, indent=2))
        return 0

    print(f"=== Safe-Migrator Leased Batch #{target_batch['batch_id']} ({len(target_batch['files'])} files) ===")
    for f in target_batch["files"]:
        hits = target_batch.get("match_counts", {}).get(f, "?")
        print(f"  - {f} (initial matches: {hits})")
    return 0


def cmd_mark_done(args: argparse.Namespace, state_path: Path) -> int:
    state = load_state(state_path)
    batches: List[Dict[str, object]] = state["batches"]  # type: ignore[assignment]

    active: Optional[Dict[str, object]] = None
    for b in batches:
        if args.batch_id is not None and int(b["batch_id"]) == args.batch_id:
            active = b
            break
        if args.batch_id is None and b["status"] == "in_progress":
            active = b
            break

    if active is None:
        msg = "No `in_progress` batch found to mark done. Run `next-batch` first."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"[migration_tracker] ERROR: {msg}", file=sys.stderr)
        return 1

    verify_cmd = args.verify if args.verify is not None else state.get("verify_cmd")
    verify_rc = 0
    verify_out = ""

    if verify_cmd and not args.skip_verify:
        proc = subprocess.run(
            str(verify_cmd),
            shell=True,
            capture_output=True,
            text=True,
            timeout=args.timeout,
            check=False,
        )
        verify_rc = proc.returncode
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        verify_out = combined[-1500:] if len(combined) > 1500 else combined

    active["verify_exit_code"] = verify_rc
    active["verify_output"] = verify_out

    if verify_rc != 0:
        save_state(state_path, state)
        if args.json:
            print(
                json.dumps(
                    {
                        "action": "mark-done",
                        "verified": False,
                        "verify_exit_code": verify_rc,
                        "verify_output": verify_out,
                        "batch": _public_batch(active),
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"[Safe-Migrator] VERIFICATION FAILED (exit {verify_rc}) for Batch #{active['batch_id']}. Batch kept `in_progress`.",
                file=sys.stderr,
            )
            if verify_out:
                print(verify_out, file=sys.stderr)
            print("Fix the failure and re-run `mark-done`, or run `rollback` to revert this batch.", file=sys.stderr)
        return 2

    active["status"] = "done"
    active["completed_at"] = utc_now()
    active["snapshots"] = {}  # Free snapshot payload once verified green
    save_state(state_path, state)
    summary = summarize_state(state)

    if args.json:
        print(
            json.dumps(
                {
                    "action": "mark-done",
                    "verified": True,
                    "batch": _public_batch(active),
                    "summary": summary,
                },
                indent=2,
            )
        )
        return 0

    print(
        f"[Safe-Migrator] Batch #{active['batch_id']} DONE & VERIFIED! Progress: {summary['files_done']}/{summary['total_files']} files ({summary['progress_pct']}%)."
    )
    return 0


def cmd_rollback(args: argparse.Namespace, state_path: Path) -> int:
    state = load_state(state_path)
    batches: List[Dict[str, object]] = state["batches"]  # type: ignore[assignment]
    cwd = Path.cwd().resolve()

    active: Optional[Dict[str, object]] = None
    for b in batches:
        if args.batch_id is not None and int(b["batch_id"]) == args.batch_id:
            active = b
            break
        if args.batch_id is None and b["status"] == "in_progress":
            active = b
            break

    if active is None:
        msg = "No `in_progress` batch found to roll back (or specify `--batch-id`)."
        if args.json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"[migration_tracker] ERROR: {msg}", file=sys.stderr)
        return 1

    snapshots: Dict[str, Optional[str]] = active.get("snapshots", {}) or {}
    restored_via_git: List[str] = []
    restored_via_snapshot: List[str] = []

    for rel_f in active["files"]:
        fp = (cwd / rel_f).resolve()
        # Prefer pre-batch snapshot when captured (preserves exact pre-batch working state even if dirty before migration),
        # or `git checkout --` when requested / when snapshot isn't present and file is git-tracked.
        if args.git_checkout and is_git_tracked(rel_f, cwd):
            proc = subprocess.run(
                ["git", "checkout", "--", rel_f],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            if proc.returncode == 0:
                restored_via_git.append(rel_f)
                continue

        if rel_f in snapshots:
            orig_text = snapshots[rel_f]
            if orig_text is None:
                if fp.exists():
                    fp.unlink()
            else:
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(orig_text, encoding="utf-8")
            restored_via_snapshot.append(rel_f)
        elif is_git_tracked(rel_f, cwd):
            proc = subprocess.run(
                ["git", "checkout", "--", rel_f],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            if proc.returncode == 0:
                restored_via_git.append(rel_f)

    active["status"] = "rolled_back"
    active["rollback_reason"] = args.reason or "Manual/verification rollback"
    active["snapshots"] = {}
    save_state(state_path, state)
    summary = summarize_state(state)

    if args.json:
        print(
            json.dumps(
                {
                    "action": "rollback",
                    "batch": _public_batch(active),
                    "restored_via_git": restored_via_git,
                    "restored_via_snapshot": restored_via_snapshot,
                    "summary": summary,
                },
                indent=2,
            )
        )
        return 0

    print(
        f"[Safe-Migrator] Rolled back Batch #{active['batch_id']} "
        f"(git={len(restored_via_git)}, snapshot={len(restored_via_snapshot)}). Reason: {active['rollback_reason']}"
    )
    return 0


def cmd_status(args: argparse.Namespace, state_path: Path) -> int:
    state = load_state(state_path)
    summary = summarize_state(state)
    batches = [_public_batch(b) for b in state.get("batches", [])]  # type: ignore[union-attr]

    if args.json:
        print(json.dumps({"action": "status", "state_file": str(state_path), "summary": summary, "batches": batches}, indent=2))
        return 0

    counts = summary["batch_counts"]
    assert isinstance(counts, dict)
    print(
        f"=== Safe-Migrator Status | Progress: {summary['files_done']}/{summary['total_files']} files ({summary['progress_pct']}%) ==="
    )
    print(f"Goal       : {summary['goal']}")
    print(
        f"Batches    : total={summary['total_batches']} | done={counts.get('done', 0)} | "
        f"in_progress={counts.get('in_progress', 0)} | pending={counts.get('pending', 0)} | "
        f"rolled_back={counts.get('rolled_back', 0)}"
    )
    print(f"Verify Cmd : {summary['verify_cmd'] or '(none)'}")
    print("-" * 86)
    for b in batches:
        files_preview = ", ".join(b["files"][:4])
        if len(b["files"]) > 4:
            files_preview += f", ... (+{len(b['files']) - 4})"
        extra = f" [reason: {b['rollback_reason']}]" if b.get("rollback_reason") else ""
        print(f"  Batch #{int(b['batch_id']):02d} [{str(b['status']):<11}] ({len(b['files'])} files): {files_preview}{extra}")
    return 0


def _public_batch(b: Dict[str, object]) -> Dict[str, object]:
    return {k: v for k, v in b.items() if k != "snapshots"}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safe-Migrator Tracker: atomic batched migration state machine."
    )
    parser.add_argument(
        "--state-file",
        default=DEFAULT_STATE_FILE,
        help=f"Path to migration state JSON (default: {DEFAULT_STATE_FILE}).",
    )

    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_init = sub.add_parser("init", help="Scan files and initialize migration manifest.")
    p_init.add_argument("--target", default=".", help="Directory or file to scan (default: .).")
    p_init.add_argument("--pattern", default=None, help="Regex pattern matching files requiring migration.")
    p_init.add_argument("--ext", default=None, help="Comma-separated file extensions filter (e.g. py,ts).")
    p_init.add_argument("--files", nargs="*", help="Explicit file list instead of directory scan.")
    p_init.add_argument("--batch-size", type=int, default=5, help="Max files per atomic batch (default: 5).")
    p_init.add_argument("--verify-cmd", default=None, help="Shell verification command run on every mark-done.")
    p_init.add_argument("--goal", default=None, help="Human-readable migration goal.")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing state file.")
    p_init.add_argument("--json", action="store_true", help="Output JSON.")

    p_next = sub.add_parser("next-batch", help="Lease the next pending batch and snapshot pre-edit state.")
    p_next.add_argument("--json", action="store_true", help="Output JSON.")

    p_done = sub.add_parser("mark-done", help="Verify and complete the active batch.")
    p_done.add_argument("--batch-id", type=int, default=None, help="Specific batch ID (defaults to active batch).")
    p_done.add_argument("--verify", default=None, help="Override verification command for this batch.")
    p_done.add_argument("--skip-verify", action="store_true", help="Mark done without running verify_cmd.")
    p_done.add_argument("--timeout", type=int, default=120, help="Verification command timeout seconds.")
    p_done.add_argument("--json", action="store_true", help="Output JSON.")

    p_rb = sub.add_parser("rollback", help="Revert files in the active (or specified) batch.")
    p_rb.add_argument("--batch-id", type=int, default=None, help="Specific batch ID to roll back.")
    p_rb.add_argument("--reason", default=None, help="Reason for rolling back this batch.")
    p_rb.add_argument("--git-checkout", action="store_true", help="Prefer `git checkout --` for git-tracked files.")
    p_rb.add_argument("--json", action="store_true", help="Output JSON.")

    p_st = sub.add_parser("status", help="Inspect overall migration status.")
    p_st.add_argument("--json", action="store_true", help="Output JSON.")

    args = parser.parse_args(argv)
    state_path = Path(args.state_file).resolve()

    try:
        if args.subcommand == "init":
            return cmd_init(args, state_path)
        if args.subcommand == "next-batch":
            return cmd_next_batch(args, state_path)
        if args.subcommand == "mark-done":
            return cmd_mark_done(args, state_path)
        if args.subcommand == "rollback":
            return cmd_rollback(args, state_path)
        if args.subcommand == "status":
            return cmd_status(args, state_path)
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"[migration_tracker] ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
