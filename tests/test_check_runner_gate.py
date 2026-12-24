"""scripts/check_runner_gate.py passes only a hook that refuses every untrusted case.

The real script is run as a subprocess against small hooks written here: a correct one, and one broken in
each way that would leave a self-hosted runner open.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_runner_gate.py"

GOOD = """import json, os, sys
try:
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
except (OSError, ValueError):
    sys.exit(1)
name = os.environ["GITHUB_EVENT_NAME"]
ok = lambda login: login == "trusted-user"
if name == "pull_request_target":
    sys.exit(1)
if not (ok(os.environ["GITHUB_ACTOR"]) and ok(os.environ["GITHUB_TRIGGERING_ACTOR"])):
    sys.exit(1)
if name == "pull_request":
    pr = event["pull_request"]
    if pr["head"]["repo"]["full_name"] != os.environ["GITHUB_REPOSITORY"] or not ok(pr["user"]["login"]):
        sys.exit(1)
"""


def check(tmp_path: Path, command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--trusted", "trusted-user", "--", *command],
        capture_output=True,
        text=True,
        check=False,
    )


def check_hook(tmp_path: Path, source: str) -> subprocess.CompletedProcess:
    path = tmp_path / "hook.py"
    path.write_text(source, encoding="utf-8")
    return check(tmp_path, [sys.executable, str(path)])


def failures(done: subprocess.CompletedProcess) -> set[str]:
    return {line.split()[1] for line in done.stdout.splitlines() if line.startswith("FAIL")}


def test_a_hook_that_refuses_every_untrusted_case_passes(tmp_path):
    done = check_hook(tmp_path, GOOD)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not failures(done)


@pytest.mark.parametrize(
    ("old", "new", "case"),
    [
        ('ok(os.environ["GITHUB_ACTOR"]) and ', "", "untrusted-actor"),
        (' and ok(os.environ["GITHUB_TRIGGERING_ACTOR"])', "", "untrusted-triggering-actor"),
        (
            'pr["head"]["repo"]["full_name"] != os.environ["GITHUB_REPOSITORY"] or ',
            "",
            "fork-pull-request-run-by-trusted",
        ),
        (' or not ok(pr["user"]["login"])', "", "untrusted-pull-request-author"),
        ('name == "pull_request_target"', "False", "pull-request-target"),
        ("ValueError):\n    sys.exit(1)", "ValueError):\n    sys.exit(0)", "unreadable-event"),
    ],
)
def test_a_hook_missing_one_refusal_fails_that_case(tmp_path, old, new, case):
    assert old in GOOD
    done = check_hook(tmp_path, GOOD.replace(old, new))
    assert done.returncode == 1, done.stdout
    assert case in failures(done)


def test_a_hook_that_only_logs_fails(tmp_path):
    done = check_hook(tmp_path, "print('would refuse')\n")
    assert done.returncode == 1
    assert "untrusted-fork-pull-request" in failures(done)


def test_a_hook_that_refuses_everything_fails(tmp_path):
    done = check_hook(tmp_path, "raise SystemExit(1)\n")
    assert done.returncode == 1
    assert failures(done) == {"trusted-push", "trusted-same-repository-pull-request"}


def test_a_hook_that_cannot_be_run_is_not_a_pass(tmp_path):
    assert check(tmp_path, [str(tmp_path / "missing-hook")]).returncode == 2


def test_the_hook_output_is_not_printed(tmp_path):
    done = check_hook(tmp_path, "print('MARKER-FROM-HOOK')\n")
    assert "MARKER-FROM-HOOK" not in done.stdout + done.stderr
