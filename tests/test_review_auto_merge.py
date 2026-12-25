"""Auto-merge on approval: arm only when the default branch requires ci-ok and a pinned review-verdict.

Every test drives scripts/review_auto_merge.py through a fake `gh`, the same pattern as test_auto_merge.py,
so no network is used. Each negative case asserts that nothing was armed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import review_auto_merge as ram  # noqa: E402
from auto_merge import AutoMergeError  # noqa: E402

SHA = "a" * 40
APP = 5731686
CLASSIC_OK = {
    "protected": True,
    "protection": {
        "enabled": True,
        "required_status_checks": {
            "checks": [{"context": "ci-ok", "app_id": 15368}, {"context": "review-verdict", "app_id": APP}],
            "contexts": ["ci-ok", "review-verdict"],
        },
    },
}


def pr(**changes):
    base = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "autoMergeRequest": None, "headRefOid": SHA}
    base.update(changes)
    return json.dumps(base)


def ruleset(*checks):
    return json.dumps([{"type": "required_status_checks", "parameters": {"required_status_checks": list(checks)}}])


class Gh:
    """A fake `gh`: answers by prefix of the joined arguments, records every call, fails on the unexpected."""

    def __init__(self, answers, fail=()):
        self.answers = answers
        self.fail = set(fail)
        self.calls: list[str] = []

    def __call__(self, args):
        text = " ".join(args)
        self.calls.append(text)
        for prefix, value in self.answers.items():
            if text.startswith(prefix):
                if prefix in self.fail:
                    raise AutoMergeError(f"gh {args[0]} {args[1]} failed: refused")
                return value
        raise AssertionError(f"unexpected gh call: {text}")

    def merged(self):
        return [c for c in self.calls if c.startswith("pr merge")]


def base_answers(**overrides):
    answers = {
        "pr view 7": pr(),
        "api repos/{owner}/{repo} --jq .default_branch": "main\n",
        "api repos/{owner}/{repo}/pulls/7": "null\n",
        "api repos/{owner}/{repo}/branches/main": json.dumps(CLASSIC_OK),
        "api repos/{owner}/{repo}/rules/branches/main": "[]",
        "pr merge 7 --auto": "",
        "pr merge 7 --disable-auto": "",
    }
    answers.update(overrides)
    return answers


def run(gh, outcome="success", sha=SHA, method="squash"):
    return ram.reconcile(gh, "7", outcome, sha, method)


def drive(gh, capsys, outcome="success", sha=SHA):
    """Run the entry point, as the workflow does. A refused gh call must surface here as a notice."""
    env = {"PR_NUMBER": "7", "OUTCOME": outcome, "SHA": sha, "MERGE_METHOD": ""}
    code = ram.main(run_gh=gh, env=env)
    return code, capsys.readouterr().out


# --- arming: the one positive path -------------------------------------------------


def test_arms_when_classic_protection_requires_ci_ok_and_pinned_review_verdict():
    gh = Gh(base_answers())
    action, note = run(gh)
    assert action == "enable"
    assert gh.merged() == [f"pr merge 7 --auto --squash --match-head-commit {SHA}"]
    assert "armed" in note


def test_arms_when_rulesets_carry_the_pinned_review_verdict():
    gh = Gh(
        base_answers(
            **{
                "api repos/{owner}/{repo}/branches/main": json.dumps({"protected": False}),
                "api repos/{owner}/{repo}/rules/branches/main": ruleset(
                    {"context": "ci-ok", "integration_id": None},
                    {"context": "review-verdict", "integration_id": APP},
                ),
            }
        )
    )
    assert run(gh)[0] == "enable"


def test_merge_method_is_passed_through():
    gh = Gh(base_answers())
    run(gh, method="rebase")
    assert gh.merged()[0].startswith("pr merge 7 --auto --rebase ")


# --- negative cases: nothing is armed ------------------------------------------------


@pytest.mark.parametrize(
    "classic_checks",
    [
        # review-verdict without a pin: any token could post it
        [{"context": "ci-ok", "app_id": 15368}, {"context": "review-verdict", "app_id": None}],
        # review-verdict pinned to some other App
        [{"context": "ci-ok", "app_id": 15368}, {"context": "review-verdict", "app_id": 1}],
        # ci-ok missing
        [{"context": "review-verdict", "app_id": APP}],
        # nothing required at all
        [],
    ],
)
def test_classic_protection_that_does_not_meet_the_policy_arms_nothing(classic_checks):
    protection = {"protection": {"required_status_checks": {"checks": classic_checks, "contexts": []}}}
    gh = Gh(base_answers(**{"api repos/{owner}/{repo}/branches/main": json.dumps(protection)}))
    action, note = run(gh)
    assert action == "unmet"
    assert gh.merged() == []
    assert "not armed" in note


def test_legacy_context_names_never_count_as_pinned_review_verdict():
    protection = {"protection": {"required_status_checks": {"checks": [], "contexts": ["ci-ok", "review-verdict"]}}}
    gh = Gh(base_answers(**{"api repos/{owner}/{repo}/branches/main": json.dumps(protection)}))
    assert run(gh)[0] == "unmet"
    assert gh.merged() == []


def test_ruleset_review_verdict_without_integration_id_arms_nothing():
    gh = Gh(
        base_answers(
            **{
                "api repos/{owner}/{repo}/branches/main": json.dumps({"protected": False}),
                "api repos/{owner}/{repo}/rules/branches/main": ruleset(
                    {"context": "ci-ok", "integration_id": None},
                    {"context": "review-verdict", "integration_id": None},
                ),
            }
        )
    )
    assert run(gh)[0] == "unmet"
    assert gh.merged() == []


def test_no_protection_and_no_rules_arms_nothing():
    gh = Gh(
        base_answers(
            **{
                "api repos/{owner}/{repo}/branches/main": json.dumps({"protected": False}),
                "api repos/{owner}/{repo}/rules/branches/main": "[]",
            }
        )
    )
    assert run(gh)[0] == "unmet"
    assert gh.merged() == []


@pytest.mark.parametrize(
    "fail",
    [
        "api repos/{owner}/{repo}/branches/main",  # classic protection unreadable (403/404)
        "api repos/{owner}/{repo}/rules/branches/main",  # rulesets unreadable
    ],
)
def test_unreadable_protection_is_fail_closed(fail, capsys):
    gh = Gh(base_answers(), fail={fail})
    code, out = drive(gh, capsys)
    assert code == 0
    assert gh.merged() == []
    assert "nothing was armed" in out


def test_malformed_protection_answer_is_fail_closed(capsys):
    gh = Gh(base_answers(**{"api repos/{owner}/{repo}/branches/main": json.dumps({"protection": "yes"})}))
    code, out = drive(gh, capsys)
    assert code == 0
    assert gh.merged() == []
    assert "nothing was armed" in out


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"isDraft": True}, "draft"),
        ({"baseRefName": "feature/parent"}, "targets feature/parent"),
        ({"state": "MERGED"}, "not open"),
        ({"state": "CLOSED"}, "not open"),
        ({"headRefOid": "b" * 40}, "moved on"),
    ],
)
def test_pull_request_that_does_not_qualify_arms_nothing(changes, reason):
    gh = Gh(base_answers(**{"pr view 7": pr(**changes)}))
    action, note = run(gh)
    assert action == "none"
    assert reason in note
    assert gh.merged() == []


def test_stacked_pull_request_is_never_armed():
    gh = Gh(base_answers(**{"api repos/{owner}/{repo}/pulls/7": "object\n"}))
    action, note = run(gh)
    assert action == "none"
    assert "stack" in note
    assert gh.merged() == []


def test_already_armed_is_left_alone():
    gh = Gh(base_answers(**{"pr view 7": pr(autoMergeRequest={"enabledBy": {"login": "x"}})}))
    assert run(gh) == ("none", "auto-merge already armed on #7")
    assert gh.merged() == []


def test_refused_arm_is_a_notice_not_a_failure(capsys):
    gh = Gh(base_answers(), fail={"pr merge 7 --auto"})
    code, out = drive(gh, capsys)
    assert code == 0
    assert "auto-merge not changed" in out


# --- red outcomes disarm ----------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["failure", "error", "pending"])
def test_red_outcome_disarms_an_armed_pull_request_without_reading_protection(outcome):
    gh = Gh(base_answers(**{"pr view 7": pr(autoMergeRequest={"enabledBy": {"login": "x"}})}))
    action, _ = run(gh, outcome=outcome)
    assert action == "disable"
    assert gh.calls[-1] == "pr merge 7 --disable-auto"
    assert not any("branches" in c or "rules" in c for c in gh.calls), "a red outcome must not depend on protection"


def test_red_outcome_on_an_unarmed_pull_request_does_nothing():
    gh = Gh(base_answers())
    assert run(gh, outcome="failure")[0] == "none"
    assert gh.merged() == []


def test_red_outcome_with_a_refused_disarm_is_a_notice(capsys):
    gh = Gh(
        base_answers(**{"pr view 7": pr(autoMergeRequest={"enabledBy": {"login": "x"}})}),
        fail={"pr merge 7 --disable-auto"},
    )
    code, out = drive(gh, capsys, outcome="failure")
    assert code == 0
    assert "not changed" in out


# --- inputs and the entry point ----------------------------------------------------------


@pytest.mark.parametrize(
    "outcome, sha, method",
    [("bogus", SHA, "squash"), ("success", "xyz", "squash"), ("success", SHA, "fast-forward")],
)
def test_bad_input_is_refused(outcome, sha, method):
    with pytest.raises(ram.InputError):
        run(Gh(base_answers()), outcome=outcome, sha=sha, method=method)


def test_main_exits_zero_on_a_refused_read_and_prints_the_note(capsys):
    gh = Gh(base_answers(), fail={"api repos/{owner}/{repo}/branches/main"})
    env = {"PR_NUMBER": "7", "OUTCOME": "success", "SHA": SHA, "MERGE_METHOD": ""}
    assert ram.main(run_gh=gh, env=env) == 0
    assert "nothing was armed" in capsys.readouterr().out


def test_main_exits_one_on_bad_input(capsys):
    env = {"PR_NUMBER": "x", "OUTCOME": "success", "SHA": SHA}
    assert ram.main(run_gh=Gh(base_answers()), env=env) == 1
    assert "PR_NUMBER" in capsys.readouterr().err


def test_main_arms_and_reports(capsys):
    gh = Gh(base_answers())
    env = {"PR_NUMBER": "7", "OUTCOME": "success", "SHA": SHA, "MERGE_METHOD": "squash"}
    assert ram.main(run_gh=gh, env=env) == 0
    assert "armed on #7" in capsys.readouterr().out
    assert gh.merged()


# --- wiring: the workflow calls the script on both verdict paths, after the label, non-fatally --------


def test_review_workflow_arms_on_report_and_carry_paths():
    text = (ROOT / ".github" / "workflows" / "claude-code-review.yml").read_text(encoding="utf-8")
    assert text.count("scripts/review_auto_merge.py") == 2, "report and carry must both arm"
    assert "name: Mint the auto-merge token" in text
    assert "continue-on-error: true" in text.split("name: Mint the auto-merge token", 1)[1].split("- name:", 1)[0]
    # The label is set before the arm call, so the label caller never sees an armed, unlabelled pull request.
    report = text.split("name: Report the round on the PR", 1)[1]
    assert report.index("review-automerge-label.sh") < report.index("review_auto_merge.py")
    assert "MERGE_TOKEN" in text
