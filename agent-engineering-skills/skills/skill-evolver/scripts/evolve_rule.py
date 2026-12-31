#!/usr/bin/env python3
"""
Skill-Evolver Rule Evolution CLI (evolve_rule.py)
Zero-dependency rule validator and atomic hot-injector for `hazard_radar.py`
and `bug-archetypes.md`.

Safety Guarantees:
  1. Compiles the candidate regex and rejects invalid regular expressions or
     catastrophically broad patterns (e.g. `.*`, `.+`, empty pattern).
  2. Verifies `--positive-sample` MATCHES the rule (True Positive proof).
  3. Verifies `--negative-sample` DOES NOT MATCH the rule (False Positive guard).
  4. Atomically writes/updates `skills/deep-debug/scripts/custom_rules.json`
     (or `--rules-file <path>`) via temp-file + `os.replace`.
  5. Optionally appends a structured lesson entry to `bug-archetypes.md`
     (`--append-archetype` or `--archetype-file <path>`).

Subcommands:
  - add-rule
  - list-rules
  - remove-rule
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

SUITE_SKILLS_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CUSTOM_RULES = SUITE_SKILLS_DIR / "deep-debug" / "scripts" / "custom_rules.json"
DEFAULT_ARCHETYPES_MD = SUITE_SKILLS_DIR / "deep-debug" / "references" / "bug-archetypes.md"

VALID_LANGS = {"py", "js", "rs", "go", "c"}
VALID_SEVERITIES = {"HIGH", "MED"}
VALID_AXES = {
    "Axis 1: Temporal & Concurrency",
    "Axis 2: Reference & Ownership",
    "Axis 3: Failure & State Tearing",
    "Axis 4: Boundary & Coercion",
    "Axis 5: Resource Lifecycle",
    "Axis 6: Contract & Idempotency",
}
TRIVIAL_BROAD_PATTERNS = {"", ".", ".*", ".+", "^.*$", "\\s*", "\\w+"}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_axis(raw_axis: str) -> str:
    stripped = raw_axis.strip()
    if stripped in VALID_AXES:
        return stripped
    for candidate in VALID_AXES:
        if candidate.lower().startswith(stripped.lower()):
            return candidate
    raise ValueError(
        f"Invalid `--axis '{raw_axis}'`. Expected one of: {', '.join(sorted(VALID_AXES))}"
    )


def load_rules_store(rules_path: Path) -> Dict[str, object]:
    if not rules_path.exists():
        return {"version": 1, "updated_at": utc_now(), "rules": []}
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"version": 1, "updated_at": utc_now(), "rules": data}
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise ValueError(f"Malformed custom rules JSON at {rules_path}")
    return data


def save_rules_store(rules_path: Path, store: Dict[str, object]) -> None:
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    store["updated_at"] = utc_now()
    tmp_path = rules_path.with_suffix(rules_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, rules_path)


def validate_candidate_rule(
    rule_id: str,
    pattern_str: str,
    langs: List[str],
    severity: str,
    positive_sample: str,
    negative_sample: str,
    multiline: bool,
) -> re.Pattern[str]:
    if not re.match(r"^[A-Z0-9][A-Z0-9_-]{3,63}$", rule_id):
        raise ValueError(
            f"Invalid `--rule-id '{rule_id}'` (use 4-64 uppercase alphanumeric/hyphen chars, e.g. `CUSTOM-PY-NO-TIMEOUT`)."
        )
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"Invalid `--severity '{severity}'` (expected HIGH or MED).")
    bad_langs = set(langs) - VALID_LANGS
    if not langs or bad_langs:
        raise ValueError(f"Invalid `--langs` {langs}; allowed codes: {sorted(VALID_LANGS)}")

    if pattern_str.strip() in TRIVIAL_BROAD_PATTERNS or len(pattern_str.strip()) < 3:
        raise ValueError(f"Pattern `{pattern_str}` is dangerously broad and would flood findings.")

    if not positive_sample.strip():
        raise ValueError("`--positive-sample` cannot be empty.")
    if not negative_sample.strip():
        raise ValueError("`--negative-sample` cannot be empty.")

    flags = re.MULTILINE if multiline else 0
    try:
        compiled = re.compile(pattern_str, flags)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression `{pattern_str}`: {exc}") from exc

    # Verify positive sample matches
    pos_hit = bool(compiled.search(positive_sample)) if multiline else any(
        compiled.search(line)
        for line in positive_sample.splitlines()
        if not line.lstrip().startswith(("#", "//", "/*", "*"))
    )
    if not pos_hit:
        raise ValueError(
            f"Validation FAILED: `--positive-sample` was NOT matched by pattern `{pattern_str}`."
        )

    # Verify negative sample does NOT match (prevents false-positive rules!)
    neg_hit = bool(compiled.search(negative_sample)) if multiline else any(
        compiled.search(line)
        for line in negative_sample.splitlines()
        if not line.lstrip().startswith(("#", "//", "/*", "*"))
    )
    if neg_hit:
        raise ValueError(
            f"Validation FAILED (False Positive): `--negative-sample` falsely matched pattern `{pattern_str}`!"
        )

    return compiled


def append_archetype_markdown(
    archetype_path: Path,
    rule_entry: Dict[str, object],
    positive_sample: str,
    negative_sample: str,
) -> None:
    archetype_path.parent.mkdir(parents=True, exist_ok=True)
    existing = archetype_path.read_text(encoding="utf-8") if archetype_path.exists() else "# Evolved Bug Archetypes\n"
    rule_id = str(rule_entry["rule_id"])
    if f"[{rule_id}]" in existing:
        return  # Idempotent: avoid duplicate blocks

    lang_hint = (rule_entry.get("langs") or ["text"])[0]  # type: ignore[index]
    fence_lang = {"py": "python", "js": "ts", "rs": "rust", "go": "go", "c": "c"}.get(str(lang_hint), "text")

    block = (
        f"\n\n---\n\n"
        f"## Evolved Rule [{rule_id}]: {rule_entry['title']} ({rule_entry['axis']})\n\n"
        f"- **Severity**: `{rule_entry['severity']}` | **Languages**: `{', '.join(rule_entry['langs'])}` | **Evolved At**: `{rule_entry['created_at']}`\n"  # type: ignore[arg-type]
        f"- **Why It Breaks**: {rule_entry['explanation']}\n\n"
        f"### Vulnerable Pattern (Positive Sample)\n"
        f"```{fence_lang}\n{positive_sample.strip()}\n```\n\n"
        f"### Hardened Fix (Negative Sample)\n"
        f"```{fence_lang}\n{negative_sample.strip()}\n```\n"
    )
    archetype_path.write_text(existing.rstrip() + block, encoding="utf-8")


def cmd_add_rule(args: argparse.Namespace) -> int:
    rules_path = Path(args.rules_file).resolve()
    langs = [x.strip().lower() for x in args.langs.split(",") if x.strip()]
    severity = args.severity.strip().upper()
    axis = normalize_axis(args.axis)
    rule_id = args.rule_id.strip().upper()

    validate_candidate_rule(
        rule_id=rule_id,
        pattern_str=args.pattern,
        langs=langs,
        severity=severity,
        positive_sample=args.positive_sample,
        negative_sample=args.negative_sample,
        multiline=args.multiline,
    )

    store = load_rules_store(rules_path)
    rules_list: List[Dict[str, object]] = store["rules"]  # type: ignore[assignment]

    existing_idx = next((i for i, r in enumerate(rules_list) if r.get("rule_id") == rule_id), None)
    if existing_idx is not None and not args.overwrite:
        raise ValueError(f"Rule `{rule_id}` already exists in {rules_path}. Pass `--overwrite` to update it.")

    new_entry: Dict[str, object] = {
        "rule_id": rule_id,
        "severity": severity,
        "axis": axis,
        "langs": langs,
        "pattern": args.pattern,
        "title": args.title.strip(),
        "explanation": args.explanation.strip(),
        "multiline": bool(args.multiline),
        "positive_sample": args.positive_sample,
        "negative_sample": args.negative_sample,
        "created_at": utc_now(),
    }

    if existing_idx is not None:
        rules_list[existing_idx] = new_entry
        action_label = "updated"
    else:
        rules_list.append(new_entry)
        action_label = "added"

    save_rules_store(rules_path, store)

    archetype_updated: Optional[str] = None
    if args.append_archetype or args.archetype_file:
        arch_path = Path(args.archetype_file).resolve() if args.archetype_file else DEFAULT_ARCHETYPES_MD
        append_archetype_markdown(arch_path, new_entry, args.positive_sample, args.negative_sample)
        archetype_updated = str(arch_path)

    if args.json:
        print(
            json.dumps(
                {
                    "status": action_label,
                    "rules_file": str(rules_path),
                    "total_custom_rules": len(rules_list),
                    "archetype_updated": archetype_updated,
                    "rule": new_entry,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(
        f"[Skill-Evolver] Rule `{rule_id}` {action_label.upper()} (TP=PASS, FP=PASS) -> {rules_path} (total custom rules: {len(rules_list)})"
    )
    if archetype_updated:
        print(f"[Skill-Evolver] Appended archetype entry to {archetype_updated}")
    return 0


def cmd_list_rules(args: argparse.Namespace) -> int:
    rules_path = Path(args.rules_file).resolve()
    store = load_rules_store(rules_path)
    rules_list: List[Dict[str, object]] = store["rules"]  # type: ignore[assignment]

    if args.json:
        print(
            json.dumps(
                {
                    "rules_file": str(rules_path),
                    "exists": rules_path.exists(),
                    "total_custom_rules": len(rules_list),
                    "rules": rules_list,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"=== Skill-Evolver Custom Hazard Rules ({len(rules_list)}) | Store: {rules_path} ===")
    if not rules_list:
        print("  (no custom rules registered yet)")
        return 0
    for idx, r in enumerate(rules_list, start=1):
        langs_s = ",".join(r.get("langs", []))  # type: ignore[arg-type]
        print(f"  [{idx:02d}] {r['rule_id']} [{r['severity']}] ({langs_s}) | {r['axis']}")
        print(f"       Title  : {r['title']}")
        print(f"       Pattern: {r['pattern']}")
    return 0


def cmd_remove_rule(args: argparse.Namespace) -> int:
    rules_path = Path(args.rules_file).resolve()
    store = load_rules_store(rules_path)
    rules_list: List[Dict[str, object]] = store["rules"]  # type: ignore[assignment]
    target_id = args.rule_id.strip().upper()
    kept = [r for r in rules_list if str(r.get("rule_id", "")).upper() != target_id]
    removed = len(rules_list) - len(kept)

    if removed == 0:
        raise ValueError(f"Rule `{target_id}` not found in {rules_path}.")

    store["rules"] = kept
    if kept or rules_path.exists():
        save_rules_store(rules_path, store)

    if args.json:
        print(json.dumps({"status": "removed", "rule_id": target_id, "remaining": len(kept)}, indent=2))
    else:
        print(f"[Skill-Evolver] Removed `{target_id}` ({len(kept)} custom rules remaining).")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Skill-Evolver: validate positive/negative samples and hot-plug rules into hazard_radar.py."
    )
    parser.add_argument(
        "--rules-file",
        default=str(DEFAULT_CUSTOM_RULES),
        help=f"Target custom_rules.json path (default: {DEFAULT_CUSTOM_RULES}).",
    )

    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_add = sub.add_parser("add-rule", help="Validate and hot-inject a new hazard rule.")
    p_add.add_argument("--rule-id", required=True, help="Unique uppercase ID (e.g. CUSTOM-PY-NO-TIMEOUT).")
    p_add.add_argument("--severity", default="HIGH", help="HIGH or MED (default: HIGH).")
    p_add.add_argument("--axis", required=True, help="Six-Axis name or prefix (e.g. 'Axis 5' or full axis string).")
    p_add.add_argument("--langs", required=True, help="Comma-separated language codes (`py,js,rs,go,c`).")
    p_add.add_argument("--pattern", required=True, help="Python regular expression matching the hazard.")
    p_add.add_argument("--title", required=True, help="Concise human-readable hazard title.")
    p_add.add_argument("--explanation", required=True, help="Root-cause explanation and recommended fix.")
    p_add.add_argument("--positive-sample", required=True, help="Vulnerable code sample that MUST match.")
    p_add.add_argument("--negative-sample", required=True, help="Safe/fixed code sample that MUST NOT match.")
    p_add.add_argument("--multiline", action="store_true", help="Evaluate regex across multiple lines.")
    p_add.add_argument("--overwrite", action="store_true", help="Overwrite existing rule with same ID.")
    p_add.add_argument("--append-archetype", action="store_true", help="Also append lesson to bug-archetypes.md.")
    p_add.add_argument("--archetype-file", default=None, help="Custom markdown path for archetype append.")
    p_add.add_argument("--json", action="store_true", help="Output JSON.")

    p_lst = sub.add_parser("list-rules", help="List currently installed custom hazard rules.")
    p_lst.add_argument("--json", action="store_true", help="Output JSON.")

    p_rm = sub.add_parser("remove-rule", help="Remove a custom rule by ID.")
    p_rm.add_argument("--rule-id", required=True, help="Rule ID to remove.")
    p_rm.add_argument("--json", action="store_true", help="Output JSON.")

    args = parser.parse_args(argv)

    try:
        if args.subcommand == "add-rule":
            return cmd_add_rule(args)
        if args.subcommand == "list-rules":
            return cmd_list_rules(args)
        if args.subcommand == "remove-rule":
            return cmd_remove_rule(args)
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"[evolve_rule] ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
