"""Pick the runner for a run: the caller's self-hosted label only when every condition holds.

The decision is `decide` (tested in tests/test_select_runner.py); the workflow only runs `main`. Inputs
arrive through the environment, never through interpolation into a shell:

    EVENT_NAME, ACTOR, TRIGGERING_ACTOR, REPO_VISIBILITY, REPO, PR_AUTHOR, PR_HEAD_REPO,
    TRUSTED_RUNS_ON (a JSON string, or a non-empty JSON list of strings), TRUSTED_ACTORS (a JSON list)

Self-hosted is chosen only when ALL hold:

- the repository visibility is exactly `private` (public, internal and missing all fail);
- the caller supplied a valid self-hosted label;
- the event is `push`, `pull_request` or `workflow_dispatch`;
- the actor and the triggering actor are both on the trusted list;
- for a pull request: its author is on the list and its head repository is the base repository.

Anything else, including missing or malformed input, gives `"ubuntu-latest"`. Accounts compare
case-insensitively, as GitHub logins do. Actor and pull request values are never printed: the only
output is the answer and the name of the first failed condition.

Usage: `python3 -I scripts/select_runner.py`; appends `runs-on=<json>` to the file named by
GITHUB_OUTPUT (or prints it when that is unset).
"""

from __future__ import annotations

import json
import os
import sys

HOSTED = '"ubuntu-latest"'
EVENTS = frozenset({"push", "pull_request", "workflow_dispatch"})


def _parse_label(raw: str) -> str | None:
    """The self-hosted `runs-on` value as one line of JSON, or None when it is not usable."""
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(value, str):
        ok = bool(value.strip())
    else:
        ok = isinstance(value, list) and bool(value) and all(isinstance(i, str) and i.strip() for i in value)
    # json.dumps escapes control characters, so the result is always a single line.
    return json.dumps(value) if ok else None


def _parse_trusted(raw: str) -> frozenset[str]:
    """Lower-cased logins from a JSON list of strings; empty (trusts nobody) when malformed."""
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
        return frozenset()
    return frozenset(i.strip().casefold() for i in value if i.strip())


def decide(
    *,
    event_name: str,
    actor: str,
    triggering_actor: str,
    repo_visibility: str,
    repo: str,
    pr_author: str,
    pr_head_repo: str,
    trusted_runs_on: str,
    trusted_actors: str,
) -> tuple[str, str]:
    """(runs-on JSON, reason). The reason names the failed condition, or is `trusted`."""
    label = _parse_label(trusted_runs_on)
    if label is None:
        return HOSTED, "no-valid-self-hosted-label"
    if repo_visibility != "private":
        return HOSTED, "repository-not-private"
    if event_name not in EVENTS:
        return HOSTED, "event-not-allowed"
    trusted = _parse_trusted(trusted_actors)
    if not actor.strip() or actor.strip().casefold() not in trusted:
        return HOSTED, "actor-not-trusted"
    if not triggering_actor.strip() or triggering_actor.strip().casefold() not in trusted:
        return HOSTED, "triggering-actor-not-trusted"
    if event_name == "pull_request":
        if not pr_author.strip() or pr_author.strip().casefold() not in trusted:
            return HOSTED, "pr-author-not-trusted"
        # Repository full names are case-insensitive too. An empty or different head is a fork or deleted one.
        if not repo.strip() or pr_head_repo.strip().casefold() != repo.strip().casefold():
            return HOSTED, "pr-head-not-same-repository"
    return label, "trusted"


def main() -> int:
    env = os.environ.get
    answer, reason = decide(
        event_name=env("EVENT_NAME", ""),
        actor=env("ACTOR", ""),
        triggering_actor=env("TRIGGERING_ACTOR", ""),
        repo_visibility=env("REPO_VISIBILITY", ""),
        repo=env("REPO", ""),
        pr_author=env("PR_AUTHOR", ""),
        pr_head_repo=env("PR_HEAD_REPO", ""),
        trusted_runs_on=env("TRUSTED_RUNS_ON", ""),
        trusted_actors=env("TRUSTED_ACTORS", "[]"),
    )
    line = f"runs-on={answer}\n"
    target = env("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
    else:
        sys.stdout.write(line)
    print(f"select-runner: {'self-hosted' if reason == 'trusted' else 'hosted'} ({reason})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
