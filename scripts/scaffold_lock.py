#!/usr/bin/env python3
"""Check a child repository's scaffold lock (ADR 0001).

`.scaffold.lock` is JSON at the child's root:

    {"version": 1, "parent": "owner/repo", "commit": "<parent sha>",
     "files": [{"path": "agents/x.md", "parent_path": "agents/x.md",
                "kind": "build-layered", "hash": "sha256:<hex>"}]}

A `build-layered` file is the parent's text, one marker line, then the child's addendum. The hash
covers only the text above the marker, after normalising line endings, so it must equal the
parent's file at the pinned commit. Other kinds are recorded but not checked here.

`check` is offline and trusts the hash stored in the lock. Add `--verify-parent DIR`, a checkout of
the parent at the pinned commit, to recompute the hash from the parent itself; CI runs it that way,
because a child can edit the stored hash.

A repository without a lock is not enrolled: `check` exits 0. Exit codes: 0 clean, 1 a finding,
2 a configuration error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

LOCK_NAME = ".scaffold.lock"
CHECKED_KIND = "build-layered"
# One HTML comment line. It must not contain three dashes: frontmatter readers split on them.
MARKER = re.compile(r"^<!-- scaffold-lock: parent=(\S+) commit=([0-9a-f]{7,40}); [^\n]*-->$")
MARKER_TEXT = "text above this line belongs to the parent, put local additions below"


class ConfigError(Exception):
    """The lock or the inputs are unusable; nothing was checked."""


def normalize(text: str) -> str:
    """LF endings and exactly one trailing newline, so a Windows checkout hashes the same."""
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"


def digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def marker_line(parent: str, commit: str) -> str:
    return f"<!-- scaffold-lock: parent={parent} commit={commit}; {MARKER_TEXT} -->"


def split_at_marker(text: str) -> tuple[str, tuple[str, str] | None]:
    """Return (text above the marker, (parent, commit) from it), or (whole text, None)."""
    lines = normalize(text).splitlines(keepends=True)
    for i, line in enumerate(lines):
        m = MARKER.match(line.rstrip("\n"))
        if m:
            return "".join(lines[:i]), (m.group(1), m.group(2))
    return "".join(lines), None


def load_lock(path: Path) -> dict:
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"{path}: cannot read lock: {exc}") from exc
    if not isinstance(lock, dict) or lock.get("version") != 1:
        raise ConfigError(f"{path}: expected a JSON object with version 1")
    for key in ("parent", "commit", "files"):
        if key not in lock:
            raise ConfigError(f"{path}: missing '{key}'")
    for key in ("parent", "commit"):
        if not isinstance(lock[key], str) or not lock[key]:
            raise ConfigError(f"{path}: '{key}' must be a non-empty string")
    if not isinstance(lock["files"], list):
        raise ConfigError(f"{path}: 'files' must be a list")
    for n, entry in enumerate(lock["files"]):
        for key in ("path", "parent_path", "kind", "hash"):
            if not isinstance(entry, dict) or not isinstance(entry.get(key), str):
                raise ConfigError(f"{path}: files[{n}] needs a string '{key}'")
        for key in ("path", "parent_path"):
            parts = Path(entry[key]).parts
            if Path(entry[key]).is_absolute() or ".." in parts or entry[key].startswith(("/", "\\")):
                raise ConfigError(f"{path}: files[{n}].{key} must be a relative path inside the repository")
    return lock


def parent_head(parent_dir: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(parent_dir), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def check(root: Path, lock_path: Path, parent_dir: Path | None) -> list[str]:
    lock = load_lock(lock_path)
    findings: list[str] = []
    if parent_dir is not None:
        head = parent_head(parent_dir)
        if head is None:
            raise ConfigError(
                f"--verify-parent: cannot read the commit of {parent_dir}. It must be a git checkout of "
                f"{lock['parent']} at {lock['commit'][:12]}, and git must be on PATH."
            )
        if not head.startswith(lock["commit"]) and not lock["commit"].startswith(head):
            findings.append(
                f"--verify-parent: {parent_dir} is at {head[:12]}, but the lock pins {lock['commit'][:12]}"
            )
    for entry in lock["files"]:
        if entry["kind"] != CHECKED_KIND:
            continue
        path = root / entry["path"]
        label = entry["path"]
        if not path.is_file():
            findings.append(f"{label}: listed in {LOCK_NAME} but the file is missing. Restore it, or remove it from the lock.")
            continue
        above, marker = split_at_marker(path.read_text(encoding="utf-8"))
        if marker is None:
            findings.append(
                f"{label}: no scaffold-lock marker line. A layered file is the parent's text, then the marker "
                f"(`{marker_line(lock['parent'], lock['commit'])}`), then local additions."
            )
            continue
        if marker != (lock["parent"], lock["commit"]):
            findings.append(
                f"{label}: marker names {marker[0]}@{marker[1][:12]}, the lock pins "
                f"{lock['parent']}@{lock['commit'][:12]}. Move both together."
            )
        if digest(above) != entry["hash"]:
            findings.append(
                f"{label}: the text above the marker was edited, and it belongs to {lock['parent']}. "
                f"Either move the change below the marker, or promote it to the parent and take it back from there."
            )
        if parent_dir is not None:
            parent_file = parent_dir / entry["parent_path"]
            if not parent_file.is_file():
                findings.append(f"{label}: {entry['parent_path']} does not exist in the parent at the pinned commit.")
            elif digest(parent_file.read_text(encoding="utf-8")) != entry["hash"]:
                findings.append(
                    f"{label}: the hash in {LOCK_NAME} does not match {entry['parent_path']} in the parent at "
                    f"{lock['commit'][:12]}. The lock was edited, or the pin is wrong."
                )
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="verify every build-layered file in the lock")
    c.add_argument("--root", type=Path, default=Path("."), help="child repository root (default: .)")
    c.add_argument("--verify-parent", type=Path, default=None, metavar="DIR",
                   help="checkout of the parent at the pinned commit; recompute hashes from it")
    args = ap.parse_args(argv)
    lock_path = args.root / LOCK_NAME
    if not lock_path.is_file():
        return 0
    try:
        findings = check(args.root, lock_path, args.verify_parent)
    except ConfigError as exc:
        print(f"scaffold-lock: {exc}", file=sys.stderr)
        return 2
    for f in findings:
        print(f"scaffold-lock: {f}", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
