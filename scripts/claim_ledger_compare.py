#!/usr/bin/env python3
"""Claim ledger floor: compare a PR's declared trust-boundary claims with the paths it touches.

Deterministic, stdlib-only, no model, no secrets. The only rule that can FAIL is a boundary lie:
a mapped boundary category was touched but not declared. Everything else is a WARN.

Exit codes: 0 pass or warn (and any verdict in warn mode), 1 FAIL in enforce mode, 2 crash.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import re
import sys
from pathlib import Path

# `python3 -I` ignores the script directory, so add it explicitly. In CI this file runs from
# the base checkout (trusted/scripts), so the import below never reads head-controlled code.
TRUSTED_SCRIPTS = Path(__file__).resolve().parent
if str(TRUSTED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(TRUSTED_SCRIPTS))

from validate_pr_evidence import declared_json  # noqa: E402

CONTEXT = "claim-ledger / floor"

# PR-template checkbox label -> boundary category key (kept literal; tests assert it matches the template).
LABEL_TABLE = {
    "ForgeCore / Workspace / AuthorizationGrant changed": "forgecore",
    "MCP / HTTP / SSE / RPC boundary changed": "control_plane",
    "Protocol identity / provenance / evidence changed": "protocol",
    "Kotlin Multiplatform boundary changed": "kmp",
}

FORGE_IMPORT_RE = re.compile(r"^\+\s*use\s+forge_core::", re.MULTILINE)
RS_DIFF_HEADER_RE = re.compile(r"^\+\+\+ b/(?P<path>\S+)$", re.MULTILINE)


def load_map(path: Path) -> dict[str, list[str]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: list(v) for k, v in raw.items() if not k.startswith("_") and isinstance(v, list)}


def touched_categories(changed: list[str], boundary_map: dict[str, list[str]]) -> dict[str, list[str]]:
    touched: dict[str, list[str]] = {}
    for category, globs in boundary_map.items():
        hits = [f for f in changed if any(fnmatch.fnmatchcase(f, g) for g in globs)]
        if hits:
            touched[category] = hits
    return touched


def declared_categories(declared: dict) -> tuple[set[str], list[str]]:
    keys: set[str] = set()
    unknown: list[str] = []
    for label in declared.get("categories", []):
        key = LABEL_TABLE.get(label)
        if key is None:
            unknown.append(label)
        else:
            keys.add(key)
    return keys, unknown


def unmapped_forge_imports(patch: str, boundary_map: dict[str, list[str]]) -> list[str]:
    """Files adding `use forge_core::` outside the forgecore globs (advisory WARN)."""
    if not patch:
        return []
    forge_globs = boundary_map.get("forgecore", [])
    found: list[str] = []
    # Split per file so an added import is attributed to its own path.
    for chunk in re.split(r"(?m)^diff --git ", patch):
        header = RS_DIFF_HEADER_RE.search(chunk)
        if not header or not FORGE_IMPORT_RE.search(chunk):
            continue
        path = header.group("path")
        if not any(fnmatch.fnmatchcase(path, g) for g in forge_globs):
            found.append(path)
    return sorted(found)


def evaluate(body: str | None, changed: list[str], boundary_map: dict[str, list[str]], patch: str = "") -> dict:
    declared = declared_json(body)
    touched = touched_categories(changed, boundary_map)
    declared_keys, unknown_labels = declared_categories(declared)
    fails: list[str] = []
    warns: list[str] = []

    if touched:
        names = ", ".join(sorted(touched))
        if not declared["parse_ok"]:
            fails.append(f"declaration missing or unparseable but boundary touched: {names}")
        elif declared["no_impact"]:
            fails.append(f"declared no trusted-boundary impact but touched: {names}")
        else:
            undeclared = sorted(set(touched) - declared_keys)
            if undeclared:
                fails.append(f"touched but not declared: {', '.join(undeclared)}")
    over = sorted(declared_keys - set(touched))
    if over:
        warns.append(f"declared but not touched: {', '.join(over)}")
    if unknown_labels:
        warns.append(f"{len(unknown_labels)} checked boundary label(s) not in the label table")
    if not declared["has_commands"]:
        warns.append("Commands run section is empty")
    extra = unmapped_forge_imports(patch, boundary_map)
    if extra:
        warns.append(f"unmapped boundary candidate (forge_core import outside forgecore paths): {', '.join(extra)}")

    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")
    declared_text = ", ".join(sorted(declared_keys)) if declared_keys else "none"
    derived_text = ", ".join(sorted(touched)) if touched else "none"
    return {
        "verdict": verdict,
        "fails": fails,
        "warns": warns,
        "declared": declared_text,
        "derived": derived_text,
        "touched": {k: len(v) for k, v in sorted(touched.items())},
    }


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ledger(result: dict, body: str | None, changed: list[str]) -> dict:
    """Hashes and counts only. No PR text and no file names are copied into the artifact."""
    return {
        "context": CONTEXT,
        "verdict": result["verdict"],
        "declared": result["declared"],
        "derived": result["derived"],
        "touched_file_counts": result["touched"],
        "body_sha256": _sha(body or ""),
        "changed_files_sha256": _sha("\n".join(sorted(changed))),
        "fail_count": len(result["fails"]),
        "warn_count": len(result["warns"]),
    }


def render_summary(result: dict, mode: str) -> str:
    lines = [f"declared: {result['declared']} | derived: {result['derived']}", ""]
    lines.append(f"**{CONTEXT}: {result['verdict']}** (mode: {mode})")
    for item in result["fails"]:
        lines.append(f"- FAIL: {item}")
    for item in result["warns"]:
        lines.append(f"- WARN: {item}")
    return "\n".join(lines) + "\n"


def run(args: argparse.Namespace) -> int:
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    body = (event.get("pull_request") or {}).get("body")
    changed = [ln.strip() for ln in Path(args.changed_files).read_text(encoding="utf-8").splitlines() if ln.strip()]
    patch = Path(args.patch).read_text(encoding="utf-8", errors="replace") if args.patch else ""
    result = evaluate(body, changed, load_map(Path(args.map)), patch)

    summary = render_summary(result, args.mode)
    sys.stdout.write(summary)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as handle:
            handle.write(summary)
    if args.ledger:
        Path(args.ledger).write_text(json.dumps(ledger(result, body, changed), indent=2) + "\n", encoding="utf-8")

    if result["verdict"] == "FAIL":
        if args.mode == "enforce":
            return 1
        for item in result["fails"]:
            print(f"::warning::{CONTEXT} would fail in enforce mode: {item}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--map", required=True)
    parser.add_argument("--changed-files", required=True)
    parser.add_argument("--patch", default="")
    parser.add_argument("--mode", choices=["warn", "enforce"], default="warn")
    parser.add_argument("--summary", default="")
    parser.add_argument("--ledger", default="")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except Exception as exc:  # crash is exit 2, never confused with a FAIL verdict
        print(f"{CONTEXT}: crashed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
