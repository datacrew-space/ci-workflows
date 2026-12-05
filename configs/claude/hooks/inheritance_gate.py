#!/usr/bin/env python3
"""PreToolUse hook for Write and Edit: inheritance prompts (ADR 0001). Standard library only, offline.

Reads the hook JSON on stdin and does one of three things:

  - a NEW file inside a git repository: prints a non-blocking `additionalContext` note telling the
    agent to run `python3 -I scripts/find_upstream.py <topic>` first, when that script exists in the
    repository;
  - an edit or write that changes the PARENT-OWNED text of a file listed in the repository's
    `.scaffold.lock` (the text above the `scaffold-lock` marker): prints `permissionDecision: "ask"`
    with the two ways out, worded as the commit check words them;
  - anything else, and any internal error: exits 0 with no output.

Only the locked-text gate can ever stop an edit, and even it only asks. The lock logic is not copied
here: `scripts/scaffold_lock.py` is imported by path, from the repository being edited, else from the
file of the same name that `bootstrap_claude_settings.py` installs next to this hook. With neither,
the gate does nothing.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

LOCK_NAME = ".scaffold.lock"
LOCK_MODULE = Path("scripts") / "scaffold_lock.py"
FIND_UPSTREAM = Path("scripts") / "find_upstream.py"
CHECKED_KIND = "build-layered"


def find_dir_with(start: Path, name: str) -> Path | None:
    """Nearest ancestor of `start` (itself included) that holds `name`."""
    for directory in (start, *start.parents):
        if (directory / name).exists():
            return directory
    return None


def existing_ancestor(path: Path) -> Path:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return probe if probe.is_dir() else probe.parent


def load_scaffold_lock(repo_root: Path):
    # The edited repository's own copy first, else the copy the installer put beside this hook.
    candidates = [repo_root / LOCK_MODULE, Path(__file__).resolve().parent / LOCK_MODULE.name]
    for candidate in candidates:
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location("scaffold_lock", candidate)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    return None


def locked_entry(lock_root: Path, target: Path, lock: dict) -> bool:
    wanted = target.resolve()
    for entry in lock["files"]:
        if entry["kind"] == CHECKED_KIND and (lock_root / entry["path"]).resolve() == wanted:
            return True
    return False


def new_text(tool_name: str, tool_input: dict, current: str) -> str | None:
    """The file text after the tool runs, or None when it cannot be told (the tool will fail itself)."""
    if tool_name == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    old, new = tool_input.get("old_string"), tool_input.get("new_string")
    if tool_name != "Edit" or not isinstance(old, str) or not isinstance(new, str) or old not in current:
        return None
    return current.replace(old, new) if tool_input.get("replace_all") is True else current.replace(old, new, 1)


def locked_text_decision(tool_name: str, tool_input: dict, target: Path) -> dict | None:
    lock_root = find_dir_with(target.parent, LOCK_NAME)
    if lock_root is None:
        return None
    scaffold_lock = load_scaffold_lock(lock_root)
    if scaffold_lock is None:
        return None
    lock = scaffold_lock.load_lock(lock_root / LOCK_NAME)
    if not locked_entry(lock_root, target, lock):
        return None
    current = target.read_text(encoding="utf-8")
    above, marker = scaffold_lock.split_at_marker(current)
    if marker is None:
        return None
    after = new_text(tool_name, tool_input, current)
    if after is None:
        return None
    above_after, marker_after = scaffold_lock.split_at_marker(after)
    if marker_after is not None and above_after == above:
        return None
    label = target.resolve().relative_to(lock_root.resolve()).as_posix()
    parent = lock["parent"]
    reason = (
        f"{label}: this edit changes the text above the scaffold-lock marker, and it belongs to {parent}. "
        f"Either move the change below the marker (an addendum, which applies to this repo and its children), "
        f"or promote it to the parent and take it back from there (which reaches every child)."
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }


def new_file_note(target: Path) -> dict | None:
    repo_root = find_dir_with(existing_ancestor(target.parent), ".git")
    if repo_root is None or not (repo_root / FIND_UPSTREAM).is_file():
        return None
    note = (
        "You are creating a new file. Before you write new code, run "
        "`python3 -I scripts/find_upstream.py <topic>` to see whether a parent repository already has it."
    )
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": note}}


def decide(payload: dict) -> dict | None:
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if tool_name not in ("Write", "Edit") or not isinstance(tool_input, dict):
        return None
    file_path = tool_input.get("file_path")
    if not isinstance(file_path, str) or not file_path:
        return None
    target = Path(file_path)
    if not target.exists():
        return new_file_note(target) if tool_name == "Write" else None
    if not target.is_file():
        return None
    return locked_text_decision(tool_name, tool_input, target)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        result = decide(payload) if isinstance(payload, dict) else None
        if result is not None:
            sys.stdout.write(json.dumps(result))
    except Exception:  # noqa: BLE001 - a hook must never break an edit; only the lock gate may ask
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
