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
def job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["claude-review"]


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
    assert '$TOOLING/scripts/review-fallback-once.sh' in fallback["run"]
    assert fallback["continue-on-error"] is True, "a failed fallback must still reach the classifier"


def test_the_script_the_fallback_step_calls_exists(job):
    """A rename in scripts/ would otherwise leave the step pointing at nothing."""
    run = step(job, "claude-review-fallback")["run"]
    rel = re.search(r'\$TOOLING/(\S+\.sh)', run).group(1)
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
    run = gate["run"]
    assert "/v1/models" in run
    assert "$model" in run, "the model handle must be checked against the routed ids"
    assert "fallback=ready" in run and "fallback=skip" in run
    assert gate["env"]["FALLBACK_AUTH_TOKEN"] == "${{ secrets.FALLBACK_AUTH_TOKEN }}"


def test_the_fallback_writes_into_the_folder_the_scan_and_verdict_steps_read(job):
    """Both spellings mean the same path: `$RUNNER_TEMP` is the `runner.temp` context."""
    fallback = step(job, "claude-review-fallback")
    assert fallback["env"]["REVIEW_DIR"] == "${{ runner.temp }}/review"
    assert fallback["env"]["REVIEWER_AGENT"] == "${{ runner.temp }}/agents/code-reviewer.md"
    folder = named(job, "Create the review folder")["run"]
    assert "REVIEW_DIR=$RUNNER_TEMP/review" in folder
    assert "mkdir -p" in folder
    prompt = named(job, "Take the reviewer prompt from the base branch")["run"]
    assert '$RUNNER_TEMP/agents/code-reviewer.md' in prompt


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