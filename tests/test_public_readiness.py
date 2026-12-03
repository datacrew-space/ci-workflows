"""check_public_readiness.py: tree checks, settings checks and issue text, against real temp trees.

Every term used here is invented. The property that matters most is that a report never contains the
matched term, line, path or address: CI logs of a repository that is about to go public must stay clean.
"""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_public_readiness.py"
GOOD_WORKFLOW = "on:\n  pull_request:\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if k not in {"PRIVATE_TERMS", "GH_BIN"}}
    full.update(env or {})
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=full, check=False
    )


def make_tree(root: Path, *, license_: bool = True, security: bool = True, workflow: str = GOOD_WORKFLOW) -> Path:
    (root / "README.md").write_text("# demo\n")
    if license_:
        (root / "LICENSE").write_text("MIT\n")
    if security:
        (root / "SECURITY.md").write_text("Report privately.\n")
    wf = root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(workflow)
    return root


IMPL = """\
import json, sys
table = json.load(open(sys.argv[1]))
args = sys.argv[2:]
path = [a for i, a in enumerate(args) if not a.startswith('-') and not (i and args[i-1] == '-f')][-1]
code, body = table.get(path, [1, 'not found'])
if code:
    sys.stderr.write('HTTP ' + str(code))
    sys.exit(1)
print(json.dumps(body))
"""


def fake_gh(tmp: Path, responses: dict[str, tuple[int, object]]) -> str:
    """A `gh` stand-in: `gh api <path>` prints the JSON for that path, or exits with the given code."""
    table = tmp / "responses.json"
    table.write_text(json.dumps({k: [c, b] for k, (c, b) in responses.items()}))
    impl = tmp / "gh_impl.py"
    impl.write_text(IMPL)
    if os.name == "nt":
        script = tmp / "gh.cmd"
        script.write_text(f'@"{sys.executable}" "{impl}" "{table}" %*\r\n')
    else:
        script = tmp / "gh"
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{impl}" "{table}" "$@"\n')
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def test_clean_tree_passes(tmp_path):
    r = run("--tree", str(make_tree(tmp_path)))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAIL" not in r.stdout


@pytest.mark.parametrize(
    ("kwargs", "check"),
    [({"license_": False}, "missing-file"), ({"security": False}, "missing-file")],
)
def test_missing_required_file_fails(tmp_path, kwargs, check):
    r = run("--tree", str(make_tree(tmp_path, **kwargs)))
    assert r.returncode == 1
    assert f"FAIL {check}" in r.stdout


def test_pull_request_target_fails(tmp_path):
    wf = "on:\n  pull_request_target:\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n"
    r = run("--tree", str(make_tree(tmp_path, workflow=wf)))
    assert r.returncode == 1
    assert "FAIL pull-request-target" in r.stdout


@pytest.mark.parametrize("runs_on", ["self-hosted", "${{ fromJSON(vars.CI_RUNS_ON) }}"])
def test_self_hosted_runner_on_pull_request_fails(tmp_path, runs_on):
    wf = f"on:\n  pull_request:\njobs:\n  t:\n    runs-on: {runs_on}\n    steps:\n      - run: echo\n"
    r = run("--tree", str(make_tree(tmp_path, workflow=wf)))
    assert r.returncode == 1
    assert "FAIL self-hosted-on-pull-request" in r.stdout


def test_self_hosted_runner_on_tag_push_only_is_allowed(tmp_path):
    wf = "on:\n  push:\n    tags: ['v*']\njobs:\n  t:\n    runs-on: self-hosted\n    steps:\n      - run: echo\n"
    r = run("--tree", str(make_tree(tmp_path, workflow=wf)))
    assert r.returncode == 0, r.stdout


def test_tree_with_a_token_fails_without_printing_it(tmp_path):
    make_tree(tmp_path)
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    (tmp_path / "notes.txt").write_text(f"token {token}\n")
    r = run("--tree", str(tmp_path))
    assert r.returncode == 1
    assert "FAIL secret-in-tree" in r.stdout
    assert token not in r.stdout + r.stderr
    assert "notes.txt" in r.stdout


def test_settings_protected_and_fork_approval_pass(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r": (0, {"visibility": "private", "default_branch": "main"}),
            "repos/o/r/branches/main/protection/required_status_checks": (0, {"contexts": ["ci-ok"], "checks": []}),
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (0, {"approval_policy": "all_external_contributors"}),
        },
    )
    r = run("--settings", "o/r", env={"GH_BIN": gh})
    assert r.returncode == 0, r.stdout + r.stderr


def test_settings_weak_fork_approval_fails(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r": (0, {"visibility": "private", "default_branch": "main"}),
            "repos/o/r/branches/main/protection/required_status_checks": (0, {"contexts": ["ci-ok"], "checks": []}),
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (0, {"approval_policy": "first_time_contributors"}),
        },
    )
    r = run("--settings", "o/r", env={"GH_BIN": gh})
    assert r.returncode == 1
    assert "FAIL fork-pr-approval" in r.stdout


def test_settings_missing_ci_ok_fails(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r": (0, {"visibility": "private", "default_branch": "main"}),
            "repos/o/r/branches/main/protection/required_status_checks": (0, {"contexts": ["lint"], "checks": []}),
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (0, {"approval_policy": "all_external_contributors"}),
        },
    )
    r = run("--settings", "o/r", env={"GH_BIN": gh})
    assert r.returncode == 1
    assert "FAIL branch-protection" in r.stdout


def test_settings_unavailable_protection_is_a_warning_not_a_pass(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r": (0, {"visibility": "private", "default_branch": "main"}),
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (0, {"approval_policy": "all_external_contributors"}),
        },
    )
    r = run("--settings", "o/r", env={"GH_BIN": gh})
    assert r.returncode == 0
    assert "WARN branch-protection" in r.stdout


def test_already_public_repo_is_refused(tmp_path):
    gh = fake_gh(tmp_path, {"repos/o/r": (0, {"visibility": "public", "default_branch": "main"})})
    r = run("--settings", "o/r", env={"GH_BIN": gh})
    assert r.returncode == 1
    assert "FAIL already-public" in r.stdout


def test_issue_text_with_denylist_term_fails_without_printing_it(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r/issues": (
                0,
                [{"title": "fix zebra-corp login", "body": "see hidden-host.internal"}],
            ),
            "repos/o/r/issues/comments": (0, []),
        },
    )
    terms = "# invented\nzebra-corp\nhidden-host\\.internal\n"
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": terms})
    assert r.returncode == 1
    assert "FAIL issue-text" in r.stdout
    assert "zebra-corp" not in r.stdout + r.stderr
    assert "hidden-host" not in r.stdout + r.stderr


def test_issue_text_without_denylist_fails_closed(tmp_path):
    gh = fake_gh(tmp_path, {"repos/o/r/issues": (0, []), "repos/o/r/issues/comments": (0, [])})
    r = run("--issues", "o/r", env={"GH_BIN": gh, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)})
    assert r.returncode == 2
    assert "PRIVATE_TERMS" in r.stderr


def test_clean_issue_text_passes(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r/issues": (0, [{"title": "add retry", "body": "please"}]),
            "repos/o/r/issues/comments": (0, [{"body": "done"}]),
        },
    )
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 0, r.stdout + r.stderr
