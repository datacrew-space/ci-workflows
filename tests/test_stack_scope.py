"""Which PRs the review runs for: the gate's `scope` step, tested by running its own jq filter.

An ordinary PR (base is the base branch) and an upper layer of a stack (stack base is the base branch)
are reviewed. A PR on another branch with no stack, or in a stack based elsewhere, is skipped. A PR the
step cannot classify is reviewed, never skipped.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "claude-code-review.yml"
FILTER = re.compile(r"jq -r --arg base \"\$BASE_BRANCH\" '\n(.*?)' 2> /dev/null", re.S)


def scope_script() -> str:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step = next(s for s in doc["jobs"]["gate"]["steps"] if s.get("id") == "scope")
    return step["run"]


def run_filter(pr: str, base: str = "main") -> str:
    match = FILTER.search(scope_script())
    assert match, "the scope step must classify with the jq filter"
    out = subprocess.run(
        ["jq", "-r", "--arg", "base", base, match.group(1)],
        input=pr, capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")


@needs_jq
def test_an_ordinary_pr_on_the_base_branch_is_reviewed():
    assert run_filter('{"base":{"ref":"main"},"stack":null}') == "review"
    assert run_filter('{"base":{"ref":"main"}}') == "review"


@needs_jq
def test_an_upper_layer_of_a_stack_on_the_base_branch_is_reviewed():
    pr = '{"base":{"ref":"feat-a"},"stack":{"base":{"ref":"main"},"position":2,"size":2}}'
    assert run_filter(pr) == "review"


@needs_jq
def test_an_ordinary_pr_on_another_branch_is_skipped():
    assert run_filter('{"base":{"ref":"feat-x"},"stack":null}') == "skip"
    assert run_filter('{"base":{"ref":"feat-x"}}') == "skip"


@needs_jq
def test_a_stack_based_on_another_branch_is_skipped():
    assert run_filter('{"base":{"ref":"feat-x"},"stack":{"base":{"ref":"dev"}}}') == "skip"


@needs_jq
@pytest.mark.parametrize(
    "pr",
    ['{"base":{"ref":"feat-x"},"stack":{}}', '{"base":{"ref":"feat-x"},"stack":{"base":{"ref":null}}}'],
)
def test_a_stack_the_filter_cannot_read_is_reviewed(pr):
    assert run_filter(pr) == "review"


def test_the_scope_step_fails_closed_and_reads_the_pr_over_rest():
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step = next(s for s in doc["jobs"]["gate"]["steps"] if s.get("id") == "scope")
    run = step["run"]
    assert run.index('echo "scope=review"') < run.index("gh api")
    assert "could not read the PR; reviewing" in run
    assert "cannot classify the PR; reviewing" in run
    assert "--arg base" in run and "BASE_BRANCH" in step["env"]
