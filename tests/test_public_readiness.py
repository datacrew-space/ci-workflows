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


def run(*args: str, env: dict | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if k not in {"PRIVATE_TERMS", "GH_BIN"}}
    full.update(env or {})
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=full, check=False, cwd=cwd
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
rest = sys.argv[2:]
assert rest[0] == 'api', rest
rest = rest[1:]
method, fields, path, i = None, [], None, 0
while i < len(rest):
    a = rest[i]
    if a in ('--method', '-X'):
        method = rest[i + 1]
        i += 2
    elif a in ('-f', '-F'):
        fields.append(rest[i + 1])
        i += 2
    elif a.startswith('-'):
        i += 1
    else:
        path = a
        i += 1
if method != 'GET':
    sys.stderr.write('gh api read without --method GET (a -f field would turn it into a POST)')
    sys.exit(1)
code, body = table.get(path, [1, 'not found'])
if code:
    sys.stderr.write('HTTP ' + str(code))
    sys.exit(1)
if isinstance(body, dict) and '__pages__' in body:
    for page in body['__pages__']:  # `--paginate` prints one array per page
        print(json.dumps(page))
else:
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


def wf_job(trigger: str, job_body: str) -> str:
    return f"on:\n  {trigger}:\njobs:\n  t:\n{job_body}"


STEPS = "    steps:\n      - run: echo\n"
OUTSIDER_CASES = {
    "self-hosted": ("pull_request", "    runs-on: self-hosted\n" + STEPS),
    "vars-expression": ("pull_request", "    runs-on: ${{ fromJSON(vars.CI_RUNS_ON) }}\n" + STEPS),
    "reusable-with-runner-input": (
        "pull_request",
        "    uses: o/r/.github/workflows/x.yml@abc\n    with:\n      runs-on: self-hosted\n",
    ),
    "fromjson-needs": ("pull_request", "    runs-on: ${{ fromJSON(needs.pick.outputs.r) }}\n" + STEPS),
    "matrix-os": (
        "pull_request",
        "    strategy:\n      matrix:\n        os: [self-hosted]\n    runs-on: ${{ matrix.os }}\n" + STEPS,
    ),
    "bare-label-list": ("pull_request", "    runs-on: [linux, zzcorp-runner]\n" + STEPS),
    "mixed-list": ("pull_request", "    runs-on: [ubuntu-latest, self-hosted]\n" + STEPS),
    "group-mapping": ("pull_request", "    runs-on:\n      group: mine\n" + STEPS),
    "workflow_run": ("workflow_run", "    runs-on: self-hosted\n" + STEPS),
    "issue_comment": ("issue_comment", "    runs-on: self-hosted\n" + STEPS),
    "issues": ("issues", "    runs-on: [linux, zzcorp-runner]\n" + STEPS),
    "fork": ("fork", "    runs-on: self-hosted\n" + STEPS),
    "missing-runs-on": ("pull_request", STEPS),
}


@pytest.mark.parametrize("case", sorted(OUTSIDER_CASES))
def test_runner_that_is_not_github_hosted_fails_when_an_outsider_can_trigger_it(tmp_path, case):
    trigger, body = OUTSIDER_CASES[case]
    r = run("--tree", str(make_tree(tmp_path, workflow=wf_job(trigger, body))))
    assert r.returncode == 1, r.stdout
    assert "FAIL runner-not-github-hosted" in r.stdout


@pytest.mark.parametrize(
    "runs_on",
    ["ubuntu-latest", "ubuntu-24.04", "windows-2022", "macos-14", "[ubuntu-latest]", "[ubuntu-latest, windows-latest]"],
)
def test_literal_github_hosted_runners_are_allowed_on_pull_request(tmp_path, runs_on):
    r = run("--tree", str(make_tree(tmp_path, workflow=wf_job("pull_request", f"    runs-on: {runs_on}\n" + STEPS))))
    assert r.returncode == 0, r.stdout


def test_self_hosted_runner_on_tag_push_only_is_allowed(tmp_path):
    wf = "on:\n  push:\n    tags: ['v*']\njobs:\n  t:\n    runs-on: self-hosted\n    steps:\n      - run: echo\n"
    r = run("--tree", str(make_tree(tmp_path, workflow=wf)))
    assert r.returncode == 0, r.stdout


SHA = "a" * 40
SHARED = "datacrew-space/ci-workflows/.github/workflows"
ROUTED = (
    "on:\n  pull_request:\njobs:\n"
    f"  runner:\n    uses: {SHARED}/select-runner.yml@{SHA}\n"
    f"  python:\n    needs: runner\n    uses: {SHARED}/python-ci.yml@{SHA}\n"
    "    with:\n      runs-on: ${{ needs.runner.outputs.runs-on }}\n"
    "  own:\n    needs: [runner]\n    runs-on: ${{ fromJSON(needs.runner.outputs.runs-on) }}\n"
    + STEPS
    + "  ci-ok:\n    needs: [runner, python, own]\n"
    "    runs-on: ${{ fromJSON(needs.runner.outputs.runs-on || '\"ubuntu-latest\"') }}\n" + STEPS
)


def test_jobs_routed_by_the_selector_pass_only_with_the_runner_gate(tmp_path):
    tree = str(make_tree(tmp_path, workflow=ROUTED))
    without = run("--tree", tree)
    assert without.returncode == 1 and "FAIL runner-not-github-hosted" in without.stdout
    gated = run("--tree", tree, "--runner-gate", "enforced")
    assert gated.returncode == 0, gated.stdout
    assert "WARN runner-gate-declared" in gated.stdout


@pytest.mark.parametrize("value", ["", "audit", "true"])
def test_only_the_exact_value_declares_the_runner_gate(tmp_path, value):
    r = run("--tree", str(make_tree(tmp_path, workflow=ROUTED)), "--runner-gate", value)
    assert r.returncode == 1


@pytest.mark.parametrize("case", sorted(OUTSIDER_CASES))
def test_the_runner_gate_does_not_allow_a_job_that_skips_the_selector(tmp_path, case):
    trigger, body = OUTSIDER_CASES[case]
    r = run("--tree", str(make_tree(tmp_path, workflow=wf_job(trigger, body))), "--runner-gate", "enforced")
    assert r.returncode == 1, r.stdout
    assert "FAIL runner-not-github-hosted" in r.stdout


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f"select-runner.yml@{SHA}", "select-runner.yml@main"),
        (f"{SHARED}/select-runner.yml", "o/r/.github/workflows/select-runner.yml"),
        ("    needs: [runner]\n", ""),
        ("      runs-on: ${{ needs.runner.outputs.runs-on }}", "      runs-on: '\"self-hosted\"'"),
    ],
)
def test_the_runner_gate_accepts_only_the_pinned_selector_and_its_output(tmp_path, old, new):
    assert old in ROUTED
    r = run("--tree", str(make_tree(tmp_path, workflow=ROUTED.replace(old, new))), "--runner-gate", "enforced")
    assert r.returncode == 1, r.stdout


def test_tree_with_a_token_fails_without_printing_it(tmp_path):
    make_tree(tmp_path)
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    (tmp_path / "notes.txt").write_text(f"token {token}\n")
    r = run("--tree", str(tmp_path))
    assert r.returncode == 1
    assert "FAIL secret-in-tree" in r.stdout
    assert token not in r.stdout + r.stderr
    assert "notes.txt" in r.stdout


def test_a_path_that_matches_the_denylist_is_not_printed(tmp_path):
    make_tree(tmp_path)
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    (tmp_path / "zebra-corp-notes.txt").write_text(f"token {token}\n")
    r = run("--tree", str(tmp_path), env={"PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 1
    assert "FAIL secret-in-tree" in r.stdout
    assert "zebra-corp" not in r.stdout + r.stderr
    assert "<path hidden>" in r.stdout


def test_settings_protected_and_fork_approval_pass(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r": (0, {"visibility": "private", "default_branch": "main"}),
            "repos/o/r/branches/main/protection/required_status_checks": (0, {"contexts": ["ci-ok"], "checks": []}),
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (
                0,
                {"approval_policy": "all_external_contributors"},
            ),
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
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (
                0,
                {"approval_policy": "first_time_contributors"},
            ),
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
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (
                0,
                {"approval_policy": "all_external_contributors"},
            ),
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
            "repos/o/r/actions/permissions/fork-pr-contributor-approval": (
                0,
                {"approval_policy": "all_external_contributors"},
            ),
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
    assert "denylist" in r.stderr


def test_a_comments_only_denylist_fails_closed(tmp_path):
    gh = fake_gh(tmp_path, {"repos/o/r/issues": (0, []), "repos/o/r/issues/comments": (0, [])})
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "# only a comment\n\n"})
    assert r.returncode == 2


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


def test_a_hit_on_the_second_page_of_issues_is_found(tmp_path):
    pages = [[{"number": 1, "title": "a", "body": "b"}], [{"number": 2, "title": "zebra-corp", "body": ""}]]
    gh = fake_gh(
        tmp_path,
        {"repos/o/r/issues": (0, {"__pages__": pages}), "repos/o/r/issues/comments": (0, [])},
    )
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 1
    assert "issue 2" in r.stdout
    assert "zebra-corp" not in r.stdout + r.stderr


def test_a_hit_in_a_comment_is_found_and_not_printed(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r/issues": (0, [{"number": 1, "title": "a", "body": "b"}]),
            "repos/o/r/issues/comments": (0, [{"id": 77, "body": "ping zebra-corp"}]),
        },
    )
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 1
    assert "FAIL issue-text" in r.stdout and "comment 77" in r.stdout
    assert "zebra-corp" not in r.stdout + r.stderr


def test_a_term_on_a_markdown_heading_line_is_found(tmp_path):
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r/issues": (0, [{"number": 3, "title": "t", "body": "ok\r\n# zebra-corp plan\r\n"}]),
            "repos/o/r/issues/comments": (0, []),
        },
    )
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 1


def test_a_matcher_error_while_reading_issues_fails_instead_of_passing(tmp_path):
    # An unterminated group is a pattern awk cannot compile. `check_issues` probes the whole denylist
    # first and exits 2 on it, so the probe is what fails here — the point being that a broken pattern
    # never reads as "the issue text is clean".
    gh = fake_gh(
        tmp_path,
        {
            "repos/o/r/issues": (0, [{"number": 4, "title": "t", "body": "Zq"}]),
            "repos/o/r/issues/comments": (0, []),
        },
    )
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "("})
    assert r.returncode == 2, r.stdout + r.stderr
    assert "invalid regular expression" in r.stderr
    assert "PASS issue-text" not in r.stdout


def test_a_matcher_error_while_reading_a_path_hides_the_path(tmp_path):
    """`check_tree` has no whole-denylist probe, so an uncompilable pattern reaches `shown()` per path
    and the path is withheld rather than printed. This is the branch that reports the error by hiding."""
    make_tree(tmp_path)
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    (tmp_path / "Zq-notes.txt").write_text(f"token {token}\n")
    r = run("--tree", str(tmp_path), env={"PRIVATE_TERMS": "("})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Zq-notes.txt" not in r.stdout + r.stderr
    assert "<path hidden>" in r.stdout


def test_a_gh_failure_while_reading_issues_fails(tmp_path):
    gh = fake_gh(tmp_path, {"repos/o/r/issues/comments": (0, [])})
    r = run("--issues", "o/r", env={"GH_BIN": gh, "PRIVATE_TERMS": "zebra-corp\n"})
    assert r.returncode == 1
    assert "FAIL issue-text-unreadable" in r.stdout


ENV_PATH = "repos/o/r/environments/go-public"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ((0, {"protection_rules": [{"type": "required_reviewers", "reviewers": [{"type": "User"}]}]}), 0),
        ((0, {"protection_rules": [{"type": "wait_timer"}]}), 1),
        ((0, {"protection_rules": [{"type": "required_reviewers", "reviewers": []}]}), 1),
        ((0, {"protection_rules": []}), 1),
        ((22, "not found"), 1),
    ],
)
def test_environment_needs_required_reviewers(tmp_path, response, expected):
    gh = fake_gh(tmp_path, {ENV_PATH: response})
    r = run("--environment", "o/r", env={"GH_BIN": gh})
    assert r.returncode == expected, r.stdout
    assert ("PASS environment-reviewers" in r.stdout) == (expected == 0)


def make_repo(path: Path) -> Path:
    path.mkdir()
    setup = (
        ["init", "-q", "-b", "main"],
        ["config", "user.email", "t@users.noreply.github.com"],
        ["config", "user.name", "t"],
    )
    for args in setup:
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    return path


def commit_file(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c"], check=True, capture_output=True)


def test_fingerprint_changes_with_a_new_commit_or_a_newer_issue(tmp_path):
    repo = make_repo(tmp_path / "repo")
    commit_file(repo, "a.txt", "a\n")

    def fp(updated: str) -> str:
        gh = fake_gh(
            tmp_path,
            {
                "repos/o/r/issues": (0, [{"updated_at": updated}]),
                "repos/o/r/issues/comments": (0, [{"updated_at": "2026-01-01T00:00:00Z"}]),
            },
        )
        r = run("--fingerprint", "o/r", env={"GH_BIN": gh}, cwd=repo)
        assert r.returncode == 0, r.stderr
        assert len(r.stdout.strip()) == 64
        return r.stdout.strip()

    base = fp("2026-01-02T00:00:00Z")
    assert fp("2026-01-02T00:00:00Z") == base
    assert fp("2026-01-03T00:00:00Z") != base
    commit_file(repo, "b.txt", "b\n")
    assert fp("2026-01-02T00:00:00Z") != base


SCAN_HISTORY = Path(__file__).resolve().parents[1] / "scripts" / "scan-history-secrets.sh"


def test_history_scan_names_the_commit_of_a_removed_token_and_never_the_token(tmp_path):
    repo = make_repo(tmp_path / "repo")
    commit_file(repo, "a.txt", "clean\n")
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    commit_file(repo, "leak.txt", f"token {token}\n")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
    leaked = head.stdout.strip()
    commit_file(repo, "leak.txt", "gone\n")
    r = subprocess.run(["bash", str(SCAN_HISTORY)], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert leaked[:12] in r.stdout
    assert token not in r.stdout + r.stderr


def test_history_scan_passes_a_clean_history(tmp_path):
    repo = make_repo(tmp_path / "repo")
    commit_file(repo, "a.txt", "clean\n")
    r = subprocess.run(["bash", str(SCAN_HISTORY)], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
