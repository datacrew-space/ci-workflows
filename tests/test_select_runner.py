"""select-runner.yml picks self-hosted only for trusted accounts, and outside private repositories only
when the runner gate is declared.

The shipped script is run for real as a subprocess with the environment the workflow gives it. Each
condition is broken on its own, so dropping any one of them from the script fails a test.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "select-runner.yml"
CALLER = ROOT / "examples" / "select-runner-caller.yml"
SCRIPT = ROOT / "scripts" / "select_runner.py"

HOSTED = '"ubuntu-latest"'
SELF = '["self-hosted", "linux"]'

TRUSTED_PUSH = {
    "EVENT_NAME": "push",
    "ACTOR": "trusted-user",
    "TRIGGERING_ACTOR": "trusted-user",
    "REPO_VISIBILITY": "private",
    "REPO": "org/repo",
    "PR_AUTHOR": "",
    "PR_HEAD_REPO": "",
    "TRUSTED_RUNS_ON": '["self-hosted","linux"]',
    "TRUSTED_ACTORS": '["trusted-user"]',
}
TRUSTED_PR = {
    **TRUSTED_PUSH,
    "EVENT_NAME": "pull_request",
    "PR_AUTHOR": "trusted-user",
    "PR_HEAD_REPO": "org/repo",
}


def run(tmp_path: Path, env: dict[str, str]) -> tuple[str, str]:
    """(runs-on written to GITHUB_OUTPUT, stdout) from the real script."""
    out = tmp_path / "out"
    out.write_text("", encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT")}
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        env={**base, **env, "GITHUB_OUTPUT": str(out)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and lines[0].startswith("runs-on="), lines
    return lines[0].removeprefix("runs-on="), done.stdout


def test_everything_trusted_push_is_self_hosted(tmp_path):
    assert run(tmp_path, TRUSTED_PUSH)[0] == SELF


def test_everything_trusted_pull_request_is_self_hosted(tmp_path):
    assert run(tmp_path, TRUSTED_PR)[0] == SELF


def test_workflow_dispatch_is_self_hosted(tmp_path):
    assert run(tmp_path, {**TRUSTED_PUSH, "EVENT_NAME": "workflow_dispatch"})[0] == SELF


def test_a_string_label_is_passed_through(tmp_path):
    assert run(tmp_path, {**TRUSTED_PUSH, "TRUSTED_RUNS_ON": '"my-runner"'})[0] == '"my-runner"'


def test_logins_compare_case_insensitively(tmp_path):
    env = {**TRUSTED_PR, "ACTOR": "Trusted-User", "TRIGGERING_ACTOR": "TRUSTED-USER", "PR_AUTHOR": "trusted-USER"}
    assert run(tmp_path, {**env, "PR_HEAD_REPO": "ORG/Repo"})[0] == SELF


CASES = {
    "public repository": {**TRUSTED_PR, "REPO_VISIBILITY": "public"},
    "internal repository": {**TRUSTED_PR, "REPO_VISIBILITY": "internal"},
    "missing visibility": {**TRUSTED_PR, "REPO_VISIBILITY": ""},
    "visibility only close to private": {**TRUSTED_PR, "REPO_VISIBILITY": "Private"},
    "no label": {**TRUSTED_PR, "TRUSTED_RUNS_ON": ""},
    "event pull_request_target": {**TRUSTED_PR, "EVENT_NAME": "pull_request_target"},
    "event schedule": {**TRUSTED_PUSH, "EVENT_NAME": "schedule"},
    "event issue_comment": {**TRUSTED_PUSH, "EVENT_NAME": "issue_comment"},
    "missing event": {**TRUSTED_PUSH, "EVENT_NAME": ""},
    "actor outside the list": {**TRUSTED_PR, "ACTOR": "outsider"},
    "re-run by an outsider": {**TRUSTED_PR, "TRIGGERING_ACTOR": "outsider"},
    "missing actor": {**TRUSTED_PR, "ACTOR": ""},
    "missing triggering actor": {**TRUSTED_PR, "TRIGGERING_ACTOR": ""},
    "bot author": {**TRUSTED_PR, "PR_AUTHOR": "some-app[bot]"},
    "missing author": {**TRUSTED_PR, "PR_AUTHOR": ""},
    "fork pull request": {**TRUSTED_PR, "PR_HEAD_REPO": "outsider/repo"},
    "deleted fork (no head repository)": {**TRUSTED_PR, "PR_HEAD_REPO": ""},
    "empty trusted list": {**TRUSTED_PR, "TRUSTED_ACTORS": "[]"},
    "missing trusted list": {k: v for k, v in TRUSTED_PR.items() if k != "TRUSTED_ACTORS"},
}


@pytest.mark.parametrize("env", CASES.values(), ids=CASES.keys())
def test_each_failing_condition_alone_gives_hosted(tmp_path, env):
    assert run(tmp_path, env)[0] == HOSTED


def test_an_untrusted_pr_author_does_not_matter_for_a_push(tmp_path):
    # PR fields apply only to the pull_request event.
    assert run(tmp_path, {**TRUSTED_PUSH, "PR_AUTHOR": "outsider", "PR_HEAD_REPO": "x/y"})[0] == SELF


BAD_LABELS = {
    "malformed json": "[self-hosted",
    "plain text": "self-hosted",
    "number": "3",
    "object": '{"group":"g"}',
    "empty list": "[]",
    "list with a number": '["self-hosted", 1]',
    "list with an empty string": '["self-hosted", ""]',
    "empty string": '""',
    "null": "null",
}


@pytest.mark.parametrize("label", BAD_LABELS.values(), ids=BAD_LABELS.keys())
def test_an_invalid_label_gives_hosted(tmp_path, label):
    assert run(tmp_path, {**TRUSTED_PR, "TRUSTED_RUNS_ON": label})[0] == HOSTED


BAD_ACTORS = {
    "malformed json": '["trusted-user"',
    "plain string": "trusted-user",
    "object": '{"trusted-user": true}',
    "list with a number": '["trusted-user", 1]',
}


@pytest.mark.parametrize("actors", BAD_ACTORS.values(), ids=BAD_ACTORS.keys())
def test_a_malformed_trusted_list_gives_hosted(tmp_path, actors):
    assert run(tmp_path, {**TRUSTED_PR, "TRUSTED_ACTORS": actors})[0] == HOSTED


def test_the_output_is_one_line_even_for_a_label_with_a_newline(tmp_path):
    answer, _ = run(tmp_path, {**TRUSTED_PUSH, "TRUSTED_RUNS_ON": json.dumps(["a\nruns-on=evil"])})
    assert json.loads(answer) == ["a\nruns-on=evil"]  # run() already asserted a single output line


def test_actor_and_pull_request_values_are_never_printed(tmp_path):
    secret = "Distinctive-Login-123"
    for env in (
        {**TRUSTED_PR, "ACTOR": secret, "PR_AUTHOR": secret, "PR_HEAD_REPO": secret + "/repo"},
        {**TRUSTED_PR, "ACTOR": secret, "TRUSTED_ACTORS": json.dumps([secret])},
    ):
        _, stdout = run(tmp_path, env)
        assert secret.casefold() not in stdout.casefold()


def test_without_github_output_it_prints_the_answer():
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        env={k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert f"runs-on={HOSTED}" in done.stdout


# --- Structure -----------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_it_is_a_reusable_workflow_with_the_documented_interface(doc):
    call = doc[True]["workflow_call"]  # PyYAML reads the key `on` as True
    assert call["inputs"]["trusted-runs-on"]["default"] == ""
    assert call["inputs"]["trusted-actors"]["default"] == "[]"
    assert call["outputs"]["runs-on"]["value"] == "${{ jobs.select.outputs.runs-on }}"


def test_the_selector_job_has_minimal_permissions_and_a_timeout(doc):
    assert doc["permissions"] == {}
    job = doc["jobs"]["select"]
    assert job["permissions"] == {"contents": "read"}
    assert job["timeout-minutes"] <= 10
    assert job["outputs"]["runs-on"] == "${{ steps.pick.outputs.runs-on }}"


def test_untrusted_values_reach_the_script_only_through_env(doc):
    steps = doc["jobs"]["select"]["steps"]
    pick = next(s for s in steps if s.get("id") == "pick")
    for untrusted in ("github.actor", "github.triggering_actor", "pull_request.user.login", "head.repo.full_name"):
        assert untrusted in " ".join(pick["env"].values())
    for step in steps:
        assert "${{" not in step.get("run", ""), "no expression may be interpolated into a script"
    assert pick["run"].strip() == "python3 -I ci-tooling/scripts/select_runner.py"


def test_the_script_is_checked_out_from_tooling_ref_not_the_caller(doc):
    checkout = doc["jobs"]["select"]["steps"][0]["with"]
    assert checkout["repository"] == "datacrew-space/ci-workflows"
    assert checkout["ref"] == "${{ inputs.tooling-ref }}"
    assert checkout["persist-credentials"] is False


def test_the_repository_visibility_is_exact_in_the_env(doc):
    pick = next(s for s in doc["jobs"]["select"]["steps"] if s.get("id") == "pick")
    assert pick["env"]["REPO_VISIBILITY"] == "${{ github.event.repository.visibility }}"


def test_the_example_gates_ci_ok_on_the_selector_succeeding():
    jobs = yaml.safe_load(CALLER.read_text(encoding="utf-8"))["jobs"]
    assert "select-runner.yml@" in jobs["runner"]["uses"]
    assert jobs["python-ci"]["with"]["runs-on"] == "${{ needs.runner.outputs.runs-on }}"
    assert jobs["own-job"]["runs-on"] == "${{ fromJSON(needs.runner.outputs.runs-on) }}"
    gate = jobs["ci-ok"]
    assert "runner" in gate["needs"] and gate["if"] == "always()"
    assert gate["runs-on"] == "${{ fromJSON(needs.runner.outputs.runs-on || '\"ubuntu-latest\"') }}"
    step = gate["steps"][0]
    assert step["env"]["RUNNER_RESULT"] == "${{ needs.runner.result }}"
    assert '"$RUNNER_RESULT" != "success"' in step["run"]


def test_the_docs_state_what_guards_a_public_repository():
    text = " ".join((ROOT / "docs" / "select-runner.md").read_text(encoding="utf-8").split())
    assert "public repository a pull request can edit this check" in text
    assert "the runner itself must refuse untrusted accounts" in text
    assert "scripts/check_runner_gate.py" in text and "CI_RUNNER_GATE" in text


# --- Public and internal repositories ------------------------------------------------------------------


@pytest.mark.parametrize("visibility", ["public", "internal"])
@pytest.mark.parametrize("base", [TRUSTED_PUSH, TRUSTED_PR], ids=["push", "pull_request"])
def test_a_declared_runner_gate_lets_trusted_accounts_use_self_hosted(tmp_path, visibility, base):
    env = {**base, "REPO_VISIBILITY": visibility, "RUNNER_GATE": "enforced"}
    assert run(tmp_path, env)[0] == SELF


@pytest.mark.parametrize("gate", ["", "audit", "true", "enforce", "enforced "])
def test_without_the_exact_declaration_a_public_repository_is_hosted(tmp_path, gate):
    answer, stdout = run(tmp_path, {**TRUSTED_PUSH, "REPO_VISIBILITY": "public", "RUNNER_GATE": gate})
    assert answer == HOSTED and "runner-gate-not-declared" in stdout


@pytest.mark.parametrize(
    "override",
    [
        {"ACTOR": "someone-else"},
        {"TRIGGERING_ACTOR": "someone-else"},
        {"PR_AUTHOR": "someone-else"},
        {"PR_HEAD_REPO": "someone-else/repo"},
        {"EVENT_NAME": "pull_request_target"},
        {"REPO_VISIBILITY": ""},
    ],
)
def test_the_declaration_does_not_widen_who_is_trusted(tmp_path, override):
    env = {**TRUSTED_PR, "REPO_VISIBILITY": "public", "RUNNER_GATE": "enforced", **override}
    assert run(tmp_path, env)[0] == HOSTED


def test_config_yaml_cannot_declare_the_runner_gate(tmp_path):
    text = "runners:\n  self-hosted: [a]\n  trusted-actors: [trusted-user]\n  runner-gate: enforced\n"
    assert run(tmp_path, with_config(tmp_path, text, REPO_VISIBILITY="public"))[0] == HOSTED


def test_the_declaration_comes_from_a_variable_never_from_an_input(doc):
    pick = next(s for s in doc["jobs"]["select"]["steps"] if s.get("id") == "pick")
    assert pick["env"]["RUNNER_GATE"] == "${{ vars.CI_RUNNER_GATE }}"
    assert not any("gate" in name for name in doc[True]["workflow_call"]["inputs"])


# --- The selector job's own runner ---------------------------------------------------------------------


class Text(str):
    """A string that compares as GitHub expressions do: without regard to case."""

    def __eq__(self, other):
        return self.casefold() == str(other).casefold()

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = str.__hash__


def evaluate(expression: str, env: dict[str, str]) -> str:
    """Evaluate the selector job's `runs-on` expression for the environment the script would get.

    Only the operators and functions that expression uses. `&&` and `||` return an operand, and string
    literals in the expression are compared case-insensitively too, because the context values are.
    """
    values = {
        "inputs.trusted-runs-on": env.get("TRUSTED_RUNS_ON", ""),
        "inputs.trusted-actors": env.get("TRUSTED_ACTORS", "[]"),
        "github.event.repository.visibility": env.get("REPO_VISIBILITY", ""),
        "github.event.pull_request.user.login": env.get("PR_AUTHOR", ""),
        "github.event.pull_request.head.repo.full_name": env.get("PR_HEAD_REPO", ""),
        "github.event_name": env.get("EVENT_NAME", ""),
        "github.triggering_actor": env.get("TRIGGERING_ACTOR", ""),
        "github.actor": env.get("ACTOR", ""),
        "github.repository": env.get("REPO", ""),
        "vars.CI_RUNNER_GATE": env.get("RUNNER_GATE", ""),
    }
    body = " ".join(expression.split())
    assert body.startswith("${{ fromJSON(") and body.endswith(") }}")
    body = body[len("${{ fromJSON(") : -len(") }}")]
    for name in sorted(values, key=len, reverse=True):
        body = re.sub(rf"(?<![\w.]){re.escape(name)}(?![\w.-])", f"V[{name!r}]", body)
    body = body.replace("&&", " and ").replace("||", " or ")
    scope = {
        "__builtins__": {},
        "V": {key: Text(value) for key, value in values.items()},
        "contains": lambda haystack, needle: needle.casefold() in haystack.casefold(),
        "format": lambda template, value: Text(template.replace("{0}", value)),
    }
    return eval(body, scope)  # noqa: S307 - the expression is this repository's own workflow file


PARITY = {
    "trusted push": TRUSTED_PUSH,
    "trusted pull request": TRUSTED_PR,
    "other case": {**TRUSTED_PR, "ACTOR": "Trusted-User", "PR_HEAD_REPO": "Org/Repo"},
    "manual run": {**TRUSTED_PUSH, "EVENT_NAME": "workflow_dispatch"},
    "public gated": {**TRUSTED_PR, "REPO_VISIBILITY": "public", "RUNNER_GATE": "enforced"},
    "internal gated": {**TRUSTED_PUSH, "REPO_VISIBILITY": "internal", "RUNNER_GATE": "enforced"},
    "public ungated": {**TRUSTED_PR, "REPO_VISIBILITY": "public"},
    "public audit": {**TRUSTED_PR, "REPO_VISIBILITY": "public", "RUNNER_GATE": "audit"},
    "unknown visibility": {**TRUSTED_PUSH, "REPO_VISIBILITY": "", "RUNNER_GATE": "enforced"},
    "no label": {**TRUSTED_PUSH, "TRUSTED_RUNS_ON": ""},
    "no trusted list": {**TRUSTED_PUSH, "TRUSTED_ACTORS": "[]"},
    "other event": {**TRUSTED_PUSH, "EVENT_NAME": "pull_request_target"},
    "other actor": {**TRUSTED_PUSH, "ACTOR": "someone-else"},
    "part of a login": {**TRUSTED_PUSH, "ACTOR": "trusted", "TRIGGERING_ACTOR": "trusted"},
    "re-run by another": {**TRUSTED_PUSH, "TRIGGERING_ACTOR": "someone-else"},
    "other author": {**TRUSTED_PR, "PR_AUTHOR": "someone-else"},
    "fork": {**TRUSTED_PR, "PR_HEAD_REPO": "someone-else/repo"},
}


@pytest.mark.parametrize("case", sorted(PARITY))
def test_the_selector_job_runs_where_the_script_sends_the_other_jobs(tmp_path, doc, case):
    answer = run(tmp_path, PARITY[case])[0]
    assert json.loads(evaluate(doc["jobs"]["select"]["runs-on"], PARITY[case])) == json.loads(answer)


# --- config.yaml ---------------------------------------------------------------------------------------

CONFIG = """name: my repo
unrelated: [1, 2]
runners:
  self-hosted: [self-hosted, linux]  # the local fleet
  trusted-actors:
    - trusted-user
    - "Other-User"
after: true
"""


def with_config(tmp_path: Path, text: str, **override: str) -> dict[str, str]:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8", newline="")
    return {**TRUSTED_PUSH, "TRUSTED_RUNS_ON": "", "TRUSTED_ACTORS": "[]", "CONFIG_FILE": str(path), **override}


def test_config_supplies_the_label_and_the_trusted_actors(tmp_path):
    assert run(tmp_path, with_config(tmp_path, CONFIG))[0] == SELF
    assert run(tmp_path, with_config(tmp_path, CONFIG, ACTOR="other-user", TRIGGERING_ACTOR="other-user"))[0] == SELF


def test_an_actor_missing_from_config_is_hosted(tmp_path):
    env = with_config(tmp_path, CONFIG, ACTOR="stranger", TRIGGERING_ACTOR="stranger")
    assert run(tmp_path, env)[0] == HOSTED


def test_an_input_that_is_set_wins_over_config(tmp_path):
    env = with_config(tmp_path, CONFIG, TRUSTED_ACTORS='["someone-else"]')
    assert run(tmp_path, env)[0] == HOSTED
    env = with_config(tmp_path, CONFIG, TRUSTED_RUNS_ON='"local-fleet"')
    assert run(tmp_path, env)[0] == '"local-fleet"'


def test_a_missing_file_or_no_runners_block_changes_nothing(tmp_path):
    assert run(tmp_path, {**with_config(tmp_path, CONFIG), "CONFIG_FILE": str(tmp_path / "gone.yaml")})[0] == HOSTED
    assert run(tmp_path, with_config(tmp_path, "name: x\n"))[0] == HOSTED
    # inputs alone still work with no file, as before
    assert run(tmp_path, {**TRUSTED_PUSH, "CONFIG_FILE": str(tmp_path / "gone.yaml")})[0] == SELF


@pytest.mark.parametrize(
    "text",
    [
        "runners:\n\tself-hosted: [a]\n  trusted-actors: [trusted-user]\n",  # tab
        "runners:\n  self-hosted: [a]\n  trusted-actors: [trusted-user]\nrunners:\n",  # repeated block
        "runners:\n  self-hosted: [a]\n  self-hosted: [b]\n  trusted-actors: [trusted-user]\n",  # repeated key
        "runners:\n  self-hosted: [a]\n  extra: 1\n  trusted-actors: [trusted-user]\n",  # unknown key
        "runners:\n  self-hosted: [a]\n  trusted-actors: trusted-user\n",  # actors must be a list
        "runners:\n  self-hosted: [a\n  trusted-actors: [trusted-user]\n",  # unclosed list
        "runners:\n  self-hosted: [a]\n  trusted-actors: [*]\n",  # alias or glob
        "runners:\n  self-hosted: [a]\n  trusted-actors: [trusted-user, {x: 1}]\n",  # nested
    ],
)
def test_a_config_that_does_not_fit_the_shape_gives_hosted(tmp_path, text):
    assert run(tmp_path, with_config(tmp_path, text))[0] == HOSTED


LOCAL = """local-runners:
  octocat: [self-hosted, linux]
  Hubot: [self-hosted, linux, hubot-box]
"""
OCTO = '["self-hosted", "linux"]'
HUBOT = '["self-hosted", "linux", "hubot-box"]'


def local_env(tmp_path: Path, text: str = LOCAL, **override: str) -> dict[str, str]:
    return with_config(tmp_path, text, **{"ACTOR": "octocat", "TRIGGERING_ACTOR": "octocat", **override})


def test_each_listed_account_runs_on_its_own_label(tmp_path):
    assert run(tmp_path, local_env(tmp_path))[0] == OCTO
    assert run(tmp_path, local_env(tmp_path, ACTOR="hubot", TRIGGERING_ACTOR="HUBOT"))[0] == HUBOT


def test_an_unlisted_account_is_hosted_in_the_per_account_form(tmp_path):
    env = local_env(tmp_path, ACTOR="stranger", TRIGGERING_ACTOR="stranger")
    assert run(tmp_path, env)[0] == HOSTED
    assert run(tmp_path, local_env(tmp_path, TRIGGERING_ACTOR="stranger"))[0] == HOSTED


def test_a_pull_request_uses_the_authors_label_even_when_another_account_reruns_it(tmp_path):
    pr = {"EVENT_NAME": "pull_request", "PR_HEAD_REPO": "org/repo"}
    env = local_env(tmp_path, ACTOR="hubot", TRIGGERING_ACTOR="hubot", PR_AUTHOR="octocat", **pr)
    assert run(tmp_path, env)[0] == OCTO
    env = local_env(tmp_path, PR_AUTHOR="stranger", **pr)
    assert run(tmp_path, env)[0] == HOSTED
    env = local_env(tmp_path, PR_AUTHOR="octocat", **{**pr, "PR_HEAD_REPO": "fork/repo"})
    assert run(tmp_path, env)[0] == HOSTED


def test_the_per_account_form_still_needs_a_private_repository(tmp_path):
    assert run(tmp_path, local_env(tmp_path, REPO_VISIBILITY="public"))[0] == HOSTED


def test_a_set_trusted_actors_input_turns_the_per_account_form_off(tmp_path):
    env = local_env(tmp_path, TRUSTED_ACTORS='["octocat"]', TRUSTED_RUNS_ON='"local-fleet"')
    assert run(tmp_path, env)[0] == '"local-fleet"'


def test_the_per_account_form_wins_over_the_flat_block_in_the_same_file(tmp_path):
    env = local_env(tmp_path, CONFIG + LOCAL)
    assert run(tmp_path, env)[0] == OCTO


@pytest.mark.parametrize(
    "text",
    [
        "local-runners:\n  octocat: [self-hosted]\n  OctoCat: [self-hosted]\n",  # duplicate login, case-folded
        "local-runners:\n  octocat: [self-hosted]\nlocal-runners:\n",  # repeated block
        "local-runners:\n  octo cat: [self-hosted]\n",  # not a login
        "local-runners:\n  -octocat: [self-hosted]\n",  # login may not start with a dash
        "local-runners:\n  octocat:\n",  # no label
        "local-runners:\n  octocat: []\n",  # empty label list
        "local-runners:\n  octocat: [self-hosted, {x: 1}]\n",  # nested
        "local-runners:\n\toctocat: [self-hosted]\n",  # tab
        "local-runners:\n",  # empty block
        "local-runners: [octocat]\n",  # not a mapping
    ],
)
def test_a_malformed_per_account_block_gives_hosted(tmp_path, text):
    assert run(tmp_path, local_env(tmp_path, text))[0] == HOSTED


def test_a_malformed_per_account_block_does_not_fall_back_to_the_flat_form(tmp_path):
    bad = CONFIG + "local-runners:\n  octocat: [self-hosted]\n  octocat: [other]\n"
    env = with_config(tmp_path, bad)
    assert run(tmp_path, env)[0] == HOSTED


def test_the_workflow_reads_config_from_the_base_commit_without_credentials(doc):
    steps = doc["jobs"]["select"]["steps"]
    (checkout,) = [s for s in steps if "config.yaml" in s.get("name", "")]
    assert checkout["with"]["repository"] == "${{ github.repository }}"
    assert checkout["with"]["ref"] == "${{ github.event.pull_request.base.sha || github.sha }}"
    assert checkout["with"]["sparse-checkout"] == "config.yaml"
    assert checkout["with"]["persist-credentials"] is False
    pick = next(s for s in steps if s.get("id") == "pick")
    assert pick["env"]["CONFIG_FILE"] == "caller-config/config.yaml"
    assert steps.index(checkout) < steps.index(pick)
