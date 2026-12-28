"""Arm GitHub auto-merge when the review loop approves a pull request; disarm it on any red outcome.

Run by .github/workflows/claude-code-review.yml after the verdict status (and the optional auto-merge
label) is set. It is the only place the review loop arms auto-merge without a label, so repositories get
it from the normal pin bump, with no new input or caller file.

Arming needs all of these, read live from GitHub, never trusted from the event:

  - the pull request is open, not a draft, targets the default branch and is not in a GitHub stack
    (the same rules as scripts/auto_merge.py);
  - its head is still the commit the verdict was set on (OUTCOME is for SHA);
  - the default branch requires `ci-ok` and `review-verdict`, and `review-verdict` is pinned to the review
    App (REVIEW_APP_ID). An unpinned `review-verdict` does not count: any token could post it.

If any of that is unknown (a read fails, protection is missing or unpinned) nothing is armed, and the
notice says why. A red outcome disarms an armed pull request whatever the protection says, because
disarming only ever stops a merge.

Environment: PR_NUMBER, GH_REPO and GH_TOKEN for `gh` (the token needs contents and pull-requests write),
OUTCOME (the verdict state: success, failure, error or pending), SHA (the head commit the verdict is for),
MERGE_METHOD (`squash`, `merge` or `rebase`, default `squash`).

Exit 0 for every outcome of a well-formed run, including refused reads and refused merges, which are
notices: the review's verdict is already set and must stay green. Exit 1 only for bad input.
"""

from __future__ import annotations

import json
import os
import sys

from auto_merge import AutoMergeError, RunGh, _run_gh, read_default_branch, read_stacked

REVIEW_APP_ID = 5731686
REVIEW_CONTEXT = "review-verdict"
CI_CONTEXT = "ci-ok"
METHODS = ("squash", "merge", "rebase")
PR_FIELDS = "state,isDraft,baseRefName,autoMergeRequest,headRefOid"

Required = list[tuple[str, int | None]]


class InputError(Exception):
    """An environment value is missing or malformed. The only failure that makes the step exit 1."""


def _json(text: str, what: str) -> object:
    try:
        return json.loads(text)
    except ValueError as err:
        raise AutoMergeError(f"{what} did not answer JSON") from err


def read_pr(run_gh: RunGh, number: str) -> dict:
    pr = _json(run_gh(["pr", "view", number, "--json", PR_FIELDS]), "gh pr view")
    if not isinstance(pr, dict) or not set(PR_FIELDS.split(",")) <= pr.keys():
        raise AutoMergeError("gh pr view did not answer the fields asked for")
    return pr


def required_from_protection(branch: object) -> Required:
    """Required checks from the classic branch protection, read from GET repos/O/R/branches/<default>."""
    if not isinstance(branch, dict):
        raise AutoMergeError("the branch did not answer as an object")
    protection = branch.get("protection")
    if not protection:
        return []  # no classic protection on this branch
    if not isinstance(protection, dict):
        raise AutoMergeError("branch protection did not answer as an object")
    rsc = protection.get("required_status_checks")
    if not rsc:
        return []
    if not isinstance(rsc, dict):
        raise AutoMergeError("required status checks did not answer as an object")
    out: Required = []
    for check in rsc.get("checks") or []:
        if not isinstance(check, dict) or not isinstance(check.get("context"), str):
            raise AutoMergeError("a required check did not answer with a context")
        out.append((check["context"], check.get("app_id")))
    for context in rsc.get("contexts") or []:  # legacy names: never pinned to an App
        if not isinstance(context, str):
            raise AutoMergeError("a required context is not a string")
        out.append((context, None))
    return out


def required_from_rules(rules: object) -> Required:
    """Required checks from the active rulesets, read from GET repos/O/R/rules/branches/<default>."""
    if not isinstance(rules, list):
        raise AutoMergeError("the branch rules did not answer as a list")
    out: Required = []
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("type") != "required_status_checks":
            continue
        params = rule.get("parameters")
        checks = params.get("required_status_checks") if isinstance(params, dict) else None
        if not isinstance(checks, list):
            raise AutoMergeError("a required_status_checks rule has no checks list")
        for check in checks:
            if not isinstance(check, dict) or not isinstance(check.get("context"), str):
                raise AutoMergeError("a ruleset check did not answer with a context")
            out.append((check["context"], check.get("integration_id")))
    return out


def policy_met(required: Required) -> bool:
    """True when `ci-ok` is required and `review-verdict` is required and pinned to the review App."""
    has_ci = any(context == CI_CONTEXT for context, _ in required)
    has_review = any(context == REVIEW_CONTEXT and app == REVIEW_APP_ID for context, app in required)
    return has_ci and has_review


def read_required(run_gh: RunGh, default: str) -> Required:
    """Both sources, so a repository on rulesets, classic protection, or both is read correctly.

    A read that fails raises, and the caller arms nothing: an unreadable policy is never a met one.
    """
    branch = _json(run_gh(["api", f"repos/{{owner}}/{{repo}}/branches/{default}"]), "gh api branch")
    rules = _json(run_gh(["api", f"repos/{{owner}}/{{repo}}/rules/branches/{default}"]), "gh api rules")
    return required_from_protection(branch) + required_from_rules(rules)


def reconcile(run_gh: RunGh, number: str, outcome: str, sha: str, method: str) -> tuple[str, str]:
    """Return (action, note). action is "enable", "disable", "unmet" or "none"; note is for the summary."""
    if not (number.isascii() and number.isdigit()):
        raise InputError("PR_NUMBER is not a number")
    if method not in METHODS:
        raise InputError(f"MERGE_METHOD must be one of {', '.join(METHODS)}")
    if outcome not in ("success", "failure", "error", "pending"):
        raise InputError("OUTCOME is not a verdict state")
    if not (len(sha) == 40 and all(c in "0123456789abcdef" for c in sha)):
        raise InputError("SHA is not a full commit id")

    pr = read_pr(run_gh, number)
    armed = pr["autoMergeRequest"] is not None
    if pr["state"] != "OPEN":
        return "none", "pull request is not open"

    if outcome != "success":
        if armed:
            run_gh(["pr", "merge", number, "--disable-auto"])
            return "disable", f"auto-merge disarmed on #{number}: the review is not approved"
        return "none", f"nothing to disarm on #{number}"

    if armed:
        return "none", f"auto-merge already armed on #{number}"
    if pr["headRefOid"] != sha:
        return "none", f"#{number} moved on since this verdict: the verdict is for another head"
    if pr["isDraft"]:
        return "none", f"#{number} is a draft: auto-merge is not requested"
    default = read_default_branch(run_gh)
    if pr["baseRefName"] != default:
        return "none", f"#{number} targets {pr['baseRefName']}, not {default}: auto-merge is not requested"
    if read_stacked(run_gh, number):
        return "none", f"#{number} is in a GitHub stack: auto-merge is not requested"

    if not policy_met(read_required(run_gh, default)):
        return "unmet", (
            f"auto-merge not armed on #{number}: the default branch does not require ci-ok and "
            f"review-verdict pinned to app {REVIEW_APP_ID}"
        )

    run_gh(["pr", "merge", number, "--auto", f"--{method}", "--match-head-commit", sha])
    return "enable", f"auto-merge armed on #{number} ({method}); GitHub merges once the required checks pass"


def main(run_gh: RunGh = _run_gh, env: dict[str, str] | None = None) -> int:
    values = os.environ if env is None else env
    number = values.get("PR_NUMBER", "")
    outcome = values.get("OUTCOME", "")
    sha = values.get("SHA", "")
    method = values.get("MERGE_METHOD") or "squash"
    try:
        _action, note = reconcile(run_gh, number, outcome, sha, method)
    except InputError as err:
        sys.stderr.write(f"review_auto_merge: {err}\n")
        return 1
    except AutoMergeError as err:
        # Never a failed review: the verdict is already set. Say what was not done, and why.
        note = f"auto-merge not changed on #{number}: {err}; nothing was armed"
    sys.stdout.write(note + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
