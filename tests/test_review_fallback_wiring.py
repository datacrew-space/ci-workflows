"""The reviewer fallback is wired into the review job, not only present as a script.

tests/test_review_fallback_once.py drives ``scripts/review-fallback-once.sh`` itself, with a stub
``curl``. These pins cover the workflow around it: which step runs the script, when it runs, where it
writes, and whether its verdict counts as a review result. None of that is covered elsewhere, and
each of these can break while the rest of the suite stays green - drop the step, un-gate it, point
it at another folder, or let the classifier call its output a tooling failure.

They read the workflow only. They cannot prove a live fallback run, and they do not check which
credential shape the gateway accepts (that needs the endpoint).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "claude-code-review.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def job(workflow) -> dict:
    return workflow["jobs"]["claude-review"]


@pytest.fixture(scope="module")
def respond(workflow) -> dict:
    return workflow["jobs"]["respond"]


def step(job: dict, step_id: str) -> dict:
    return next(s for s in job["steps"] if s.get("id") == step_id)


def named(job: dict, name: str) -> dict:
    return next(s for s in job["steps"] if s.get("name") == name)


def cond(s: dict) -> str:
    """The `if:` expression on one line, so a folded block scalar reads the same as a plain one."""
    return " ".join(str(s.get("if", "")).split())


def test_the_fallback_step_calls_the_script_from_the_pinned_tooling(job):
    """The script is fetched at `tooling-ref`, never from the pull request under review."""
    fallback = step(job, "claude-review-fallback")
    assert "uses" not in fallback, "the fallback is a script call, not an agent action"
    assert "$TOOLING/scripts/review-fallback-once.sh" in fallback["run"]
    assert fallback["continue-on-error"] is True, "a failed fallback must still reach the classifier"


def test_the_script_the_fallback_step_calls_exists(job):
    """A rename in scripts/ would otherwise leave the step pointing at nothing."""
    run = step(job, "claude-review-fallback")["run"]
    rel = re.search(r"\$TOOLING/(\S+\.sh)", run).group(1)
    assert (ROOT / rel).is_file(), rel


def test_the_fallback_runs_only_after_the_primary_review_failed_and_the_gate_said_ready(job):
    fallback = cond(step(job, "claude-review-fallback"))
    assert fallback.startswith("${{ always()"), fallback
    assert "steps.claude-review.outcome == 'failure'" in fallback
    assert "steps.fallback-gate.outputs.fallback == 'ready'" in fallback


def test_the_health_gate_checks_the_endpoint_and_the_model_before_the_fallback_runs(job):
    """Without it, an unrouted model or a dead gateway turns every run into a failed fallback."""
    gate = step(job, "fallback-gate")
    condition = cond(gate)
    assert condition.startswith("${{ always()"), condition
    assert "steps.claude-review.outcome == 'failure'" in condition
    assert "inputs.fallback-base-url != ''" in condition
    assert gate["continue-on-error"] is True, "an unreachable gateway must skip, not fail the job"
    assert gate["env"]["FALLBACK_AUTH_TOKEN"] == "${{ secrets.FALLBACK_AUTH_TOKEN }}"
    assert gate["env"]["FALLBACK_BASE_URL"] == "${{ inputs.fallback-base-url }}"
    assert gate["env"]["FALLBACK_MODEL"] == "${{ inputs.fallback-model }}"
    # The states live in the script so both gates share one implementation and it can be tested.
    assert "scripts/fallback-gate.sh" in gate["run"]
    assert (ROOT / "scripts" / "fallback-gate.sh").is_file()


@pytest.mark.parametrize(
    ("gate_id", "primary"),
    [("fallback-gate", "claude-review"), ("respond-fallback-gate", "respond-agent")],
)
def test_both_gates_exist_and_are_gated_on_their_own_primary_step(workflow, gate_id, primary):
    """The reviewer and the responder each carry a copy. Fixing one and not the other was the bug."""
    job = workflow["jobs"]["claude-review" if primary == "claude-review" else "respond"]
    gate = step(job, gate_id)
    condition = cond(gate)
    assert f"steps.{primary}.outcome == 'failure'" in condition
    assert "inputs.fallback-base-url != ''" in condition
    assert gate["continue-on-error"] is True
    assert gate["env"]["FALLBACK_BASE_URL"] == "${{ inputs.fallback-base-url }}"
    assert gate["env"]["FALLBACK_MODEL"] == "${{ inputs.fallback-model }}"
    assert "scripts/fallback-gate.sh" in gate["run"], f"{gate_id} must run the shared script"


def test_the_shared_gate_script_decides_every_http_state():
    """`curl -f` collapses four states into one exit code; the script must not."""
    run = (ROOT / "scripts" / "fallback-gate.sh").read_text(encoding="utf-8")
    assert "curl -sf" not in run, "-f discards the status code on any 4xx"
    assert "%{http_code}" in run
    for state in ("000", "401", "403", "2??"):
        assert state in run, f"the gate must handle {state}"
    for reason in (
        "no-url",
        "unreachable",
        "unauthorized",
        "unauthorized-no-token",
        "unauthorized-bad-token",
        "model-not-routed",
        "no-model",
        "gateway-error",
    ):
        assert reason in run, reason
    # Both verdicts are reachable: `emit` writes them, and every branch calls it.
    assert "printf 'fallback=%s\\n'" in run
    assert run.count("emit skip") >= 4 and "emit ready" in run


def test_the_fallback_writes_into_the_folder_the_scan_and_verdict_steps_read(job):
    """Both spellings mean the same path: `$RUNNER_TEMP` is the `runner.temp` context."""
    fallback = step(job, "claude-review-fallback")
    assert fallback["env"]["REVIEW_DIR"] == "${{ runner.temp }}/review"
    assert fallback["env"]["REVIEWER_AGENT"] == "${{ runner.temp }}/agents/code-reviewer.md"
    folder = named(job, "Create the review folder")["run"]
    assert "REVIEW_DIR=$RUNNER_TEMP/review" in folder
    assert "mkdir -p" in folder
    prompt = named(job, "Take the reviewer prompt from the base branch")["run"]
    assert "$RUNNER_TEMP/agents/code-reviewer.md" in prompt


def test_a_fallback_success_counts_as_a_review_result_and_is_not_called_a_tooling_failure(job):
    verdict = step(job, "verdict")
    assert verdict["env"]["AGENT_OUTCOME"] == (
        "${{ steps.claude-review-fallback.outcome == 'success' && 'success' || steps.claude-review.outcome }}"
    )
    # the classifier is for the primary step's failure only; a completed fallback is a result
    classifier = cond(named(job, "Classify claude-review outcome"))
    assert "steps.claude-review-fallback.outcome != 'success'" in classifier


def test_the_untrusted_pr_text_reaches_the_fallback_through_the_environment(job):
    """Title and body are the author's; they must never be interpolated into the shell."""
    fallback = step(job, "claude-review-fallback")
    assert "${{" not in fallback["run"]
    env = fallback["env"]
    assert env["PR_TITLE"] == "${{ github.event.pull_request.title }}"
    assert env["PR_BODY"] == "${{ github.event.pull_request.body }}"
    assert env["PR_NUMBER"] == "${{ github.event.pull_request.number }}"
    assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    assert env["FALLBACK_BASE_URL"] == "${{ inputs.fallback-base-url }}"
    assert env["FALLBACK_MODEL"] == "${{ inputs.fallback-model }}"
    assert env["BASE_BRANCH"] == "${{ github.event.pull_request.base.ref }}"
    assert env["FALLBACK_AUTH_TOKEN"] == "${{ secrets.FALLBACK_AUTH_TOKEN }}"
    # the token is scanned for on the way out, like the primary token
    assert step(job, "scan")["env"]["SCAN_ENV_NAMES"].split() == ["CLAUDE_CODE_OAUTH_TOKEN", "FALLBACK_AUTH_TOKEN"]
