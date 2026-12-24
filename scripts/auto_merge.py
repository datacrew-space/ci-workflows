"""Reconcile GitHub auto-merge on one pull request with its label and state.

Reads the pull request's live state, never the event that started the run, then does exactly one of:

  - open, not a draft, carries the label, targets the
    default branch, not in a GitHub stack, auto-merge off -> request auto-merge (`gh pr merge --auto`
                                                              merges at once if the PR is already mergeable)
  - open and no longer qualifies, auto-merge on           -> disable auto-merge
  - open, qualifies except that it is in a stack, unarmed -> nothing, and a notice says so
  - anything else                                         -> nothing

A pull request into any other branch does not qualify: a stacked one would merge into its parent branch,
which usually has no required checks, so it would merge at once and unreviewed.

A pull request in a GitHub stack never qualifies. The ordinary merge endpoints cannot merge a stacked
pull request; GitHub's stack merge lands every open layer below it without retargeting them, and this
script checks neither their reviews nor their checks. So it never calls `gh pr merge` for one, and it
never calls the stack merge endpoint itself. A stacked pull request merges through the merge-sweep gate
or the web UI.

A closed or merged pull request is never touched. Because the decision reads live state, a run that
was displaced or re-ordered by another run for the same pull request still reaches the right answer.

Run by .github/workflows/auto-merge.yml. Input is the environment: PR_NUMBER, GH_REPO and GH_TOKEN for
`gh`, AUTOMERGE_LABEL (default `automerge`) and MERGE_METHOD (`squash`, `merge` or `rebase`, default
`squash`). Exit 1 (message on stderr) when `gh` fails, answers the wrong shape, or an input is invalid.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable

METHODS = ("squash", "merge", "rebase")

RunGh = Callable[[list[str]], str]


class AutoMergeError(Exception):
    """`gh` failed, answered the wrong shape, or an input is invalid."""


def decide(pr: dict, label: str, default_branch: str, stacked: bool = False) -> str:
    """Return "enable", "disable", "stacked" or "none" for the pull request's live state.

    "stacked" means the pull request would qualify but is in a GitHub stack: nothing is armed, and the caller
    prints a notice. A stacked pull request that is armed is disarmed like any other that stops qualifying.
    """
    if pr["state"] != "OPEN":
        return "none"
    names = {entry["name"].casefold() for entry in pr["labels"]}  # GitHub label names are case-insensitive
    would_qualify = not pr["isDraft"] and label.casefold() in names and pr["baseRefName"] == default_branch
    qualifies = would_qualify and not stacked
    armed = pr["autoMergeRequest"] is not None
    if qualifies and not armed:
        return "enable"
    if not qualifies and armed:
        return "disable"
    if would_qualify and stacked:
        return "stacked"
    return "none"


def read_pr(run_gh: RunGh, number: str) -> dict:
    out = run_gh(["pr", "view", number, "--json", "state,isDraft,labels,autoMergeRequest,baseRefName"])
    try:
        pr = json.loads(out)
    except ValueError as err:
        raise AutoMergeError("gh pr view did not answer JSON") from err
    wanted = {"state", "isDraft", "labels", "autoMergeRequest", "baseRefName"}
    if not isinstance(pr, dict) or not wanted <= pr.keys():
        raise AutoMergeError("gh pr view did not answer the fields asked for")
    return pr


def read_stacked(run_gh: RunGh, number: str) -> bool:
    """True when the pull request is in a GitHub stack (its `stack` object is present)."""
    # `.stack` is an object for a pull request in a stack and null otherwise (confirmed on live stacked PRs).
    out = run_gh(["api", f"repos/{{owner}}/{{repo}}/pulls/{number}", "--jq", ".stack // null | type"]).strip()
    if out == "object":
        return True
    if out == "null":
        return False
    raise AutoMergeError("gh api did not answer whether the pull request is in a stack")


def read_default_branch(run_gh: RunGh) -> str:
    # gh fills {owner}/{repo} from GH_REPO.
    branch = run_gh(["api", "repos/{owner}/{repo}", "--jq", ".default_branch"]).strip()
    if branch in ("", "null"):
        raise AutoMergeError("gh api did not answer the default branch")
    return branch


def _run_gh(args: list[str]) -> str:
    gh = shutil.which("gh")  # resolves `gh.cmd` shims too, which a bare "gh" does not on Windows
    if gh is None:
        raise AutoMergeError("gh is not installed")
    try:
        done = subprocess.run([gh, *args], capture_output=True, text=True, timeout=60, check=True)
    except subprocess.CalledProcessError as err:
        first_line = (err.stderr or "").strip().splitlines()[:1]
        raise AutoMergeError(f"gh {args[0]} {args[1]} failed: {first_line[0] if first_line else 'no message'}") from err
    except (OSError, subprocess.SubprocessError) as err:
        raise AutoMergeError(f"could not run gh: {type(err).__name__}: {err}") from err
    return done.stdout


def reconcile(run_gh: RunGh, number: str, label: str, method: str) -> str:
    if not (number.isascii() and number.isdigit()):
        raise AutoMergeError("PR_NUMBER is not a number")
    if method not in METHODS:
        raise AutoMergeError(f"MERGE_METHOD must be one of {', '.join(METHODS)}")
    pr = read_pr(run_gh, number)
    stacked = pr["state"] == "OPEN" and read_stacked(run_gh, number)
    action = decide(pr, label, read_default_branch(run_gh), stacked)
    if action == "enable":
        run_gh(["pr", "merge", number, "--auto", f"--{method}"])
    elif action == "disable":
        run_gh(["pr", "merge", number, "--disable-auto"])
    return action


def main(run_gh: RunGh = _run_gh) -> int:
    number = os.environ.get("PR_NUMBER", "")
    label = os.environ.get("AUTOMERGE_LABEL") or "automerge"
    method = os.environ.get("MERGE_METHOD") or "squash"
    try:
        action = reconcile(run_gh, number, label, method)
    except AutoMergeError as err:
        sys.stderr.write(f"auto_merge: {err}\n")
        return 1
    messages = {
        "enable": f"requested auto-merge on #{number} ({method}); gh merges at once if already mergeable",
        "disable": f"auto-merge disabled on #{number}: it no longer qualifies",
        "stacked": f"#{number} is in a GitHub stack: auto-merge is not requested; merge it through the merge-sweep gate or the web UI",
        "none": f"nothing to change on #{number}",
    }
    sys.stdout.write(messages[action] + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
