#!/usr/bin/env python3
"""SessionStart hook: print the find-upstream digest as session context. Standard library only, offline.

Runs `scripts/find_upstream.py --hook-digest` from the session's working directory and prints its
output as `hookSpecificOutput.additionalContext`. When that script does not exist, fails, times out
or prints nothing, this hook prints nothing and exits 0: a session never waits on, or fails because
of, the digest.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path("scripts") / "find_upstream.py"
TIMEOUT_SECONDS = 5
MAX_CHARS = 9000  # Claude Code caps additionalContext at 10,000 characters


def session_dir(payload: object) -> Path:
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    return Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()


def digest(directory: Path) -> str:
    if not (directory / SCRIPT).is_file():
        return ""
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--hook-digest"],
        cwd=directory,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    return done.stdout.strip()[:MAX_CHARS] if done.returncode == 0 else ""


def main() -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            payload = {}
        text = digest(session_dir(payload))
        if text:
            sys.stdout.write(
                json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})
            )
    except (OSError, UnicodeDecodeError, subprocess.SubprocessError):
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
