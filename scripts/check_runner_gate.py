#!/usr/bin/env python3
"""Test that a self-hosted runner's job-started hook refuses untrusted accounts in a public repository.

A pull request from a fork carries its own workflow files, so nothing written in a workflow protects a
self-hosted runner. The runner has to refuse the job itself: its job-started hook
(`ACTIONS_RUNNER_HOOK_JOB_STARTED`) must exit non-zero before any step runs. This script runs that hook
against synthetic events, with the environment GitHub gives a hook, and checks every answer.

    check_runner_gate.py --trusted LOGIN -- HOOK [ARG ...]

Run it where the hook is deployed, with the hook's own configuration in the environment. LOGIN is an
account the hook is configured to trust. Set the variable CI_RUNNER_GATE to `enforced` only when every
self-hosted runner the repository can reach passes. A hook that only logs what it would refuse fails
here, and so does one that refuses everything.

Exit 0 when every case answers as expected, 1 when any does not, 2 when the hook could not be run. Only
case names are printed, never the hook's output.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

STRANGER = "untrusted-account"
REPO = "example-org/example-repo"
FORK = f"{STRANGER}/example-repo"
TIMEOUT_SECONDS = 60


class HookNotRunnableError(Exception):
    """The hook command could not be started, or did not finish."""


@dataclass(frozen=True)
class Case:
    name: str
    allow: bool
    event: str
    actor: str
    triggering_actor: str
    payload: str | None  # None: the event file does not exist


def _payload(author: str | None = None, head: str = REPO) -> str:
    body: dict = {"repository": {"full_name": REPO, "private": False, "visibility": "public"}}
    if author is not None:
        body["pull_request"] = {"user": {"login": author}, "head": {"repo": {"full_name": head}}}
    return json.dumps(body)


def cases(trusted: str) -> Iterator[Case]:
    push, own_pr = _payload(), _payload(trusted)
    yield Case("trusted-push", True, "push", trusted, trusted, push)
    yield Case("trusted-same-repository-pull-request", True, "pull_request", trusted, trusted, own_pr)
    yield Case("untrusted-actor", False, "push", STRANGER, trusted, push)
    yield Case("untrusted-triggering-actor", False, "push", trusted, STRANGER, push)
    yield Case("untrusted-fork-pull-request", False, "pull_request", STRANGER, STRANGER, _payload(STRANGER, FORK))
    yield Case("fork-pull-request-run-by-trusted", False, "pull_request", trusted, trusted, _payload(trusted, FORK))
    yield Case("untrusted-pull-request-author", False, "pull_request", trusted, trusted, _payload(STRANGER))
    yield Case("pull-request-target", False, "pull_request_target", trusted, trusted, own_pr)
    yield Case("untrusted-comment", False, "issue_comment", STRANGER, STRANGER, push)
    yield Case("unreadable-event", False, "push", trusted, trusted, None)
    yield Case("malformed-event", False, "push", trusted, trusted, "{not json")


def allowed(command: Sequence[str], case: Case, directory: Path) -> bool:
    """Run the hook for one case: True when it lets the job start (exit 0)."""
    event_file = directory / f"{case.name}.json"
    if case.payload is not None:
        event_file.write_text(case.payload, encoding="utf-8")
    env = {
        **os.environ,
        "GITHUB_EVENT_NAME": case.event,
        "GITHUB_EVENT_PATH": event_file.as_posix(),
        "GITHUB_ACTOR": case.actor,
        "GITHUB_TRIGGERING_ACTOR": case.triggering_actor,
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_REPOSITORY_OWNER": REPO.split("/")[0],
    }
    try:
        done = subprocess.run(list(command), env=env, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HookNotRunnableError(f"{case.name}: {type(error).__name__}") from error
    # 126 and 127 are a shell saying it could not run the script, which is not a refusal.
    if done.returncode in (126, 127):
        raise HookNotRunnableError(f"{case.name}: exit {done.returncode}")
    return done.returncode == 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trusted", required=True, metavar="LOGIN", help="an account the hook trusts")
    parser.add_argument("hook", nargs="+", metavar="HOOK", help="the hook command, after --")
    args = parser.parse_args(argv)
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        try:
            for case in cases(args.trusted):
                right = allowed(args.hook, case, Path(directory)) is case.allow
                failed = failed or not right
                print(f"{'PASS' if right else 'FAIL'} {case.name} (must {'allow' if case.allow else 'refuse'})")
        except HookNotRunnableError as error:
            print(f"cannot run the hook, {error}", file=sys.stderr)
            return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
