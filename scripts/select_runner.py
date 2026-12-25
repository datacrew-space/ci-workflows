"""Pick the runner for a run: the caller's self-hosted label only when every condition holds.

The decision is `decide` (tested in tests/test_select_runner.py); the workflow only runs `main`. Inputs
arrive through the environment, never through interpolation into a shell:

    EVENT_NAME, ACTOR, TRIGGERING_ACTOR, REPO_VISIBILITY, REPO, PR_AUTHOR, PR_HEAD_REPO,
    TRUSTED_RUNS_ON (a JSON string, or a non-empty JSON list of strings), TRUSTED_ACTORS (a JSON list),
    RUNNER_GATE (the repository or organization variable CI_RUNNER_GATE),
    CONFIG_FILE (optional: path to the caller's config.yaml, read from the base commit)

`TRUSTED_RUNS_ON` and `TRUSTED_ACTORS` win when the caller sets them. When one is empty, the same value is
taken from the `runners:` block of CONFIG_FILE:

    runners:
      self-hosted: [self-hosted, linux]     # or a single label
      trusted-actors: [octocat, hubot]   # or a "- login" block list

A `local-runners:` block maps each login to its own label (`octocat: [self-hosted, linux]`). When it is present
and TRUSTED_ACTORS is empty, each account runs on its own label: the pull request author for a pull request,
the actor otherwise. TRUSTED_RUNS_ON and the `runners:` block are then ignored (LOCAL_RUNNERS, a JSON object).

Other top-level keys in the file are ignored. A file that does not fit this shape gives no values, so the
answer is hosted. The parser is deliberately small: it accepts only this shape, and needs no YAML library.

Self-hosted is chosen only when ALL hold:

- the repository visibility is `private`, or it is `public` or `internal` AND the runner gate is declared
  (RUNNER_GATE is `enforced`): the self-hosted runners themselves refuse untrusted accounts, which
  scripts/check_runner_gate.py tests. This declaration is read from a variable only, never from a workflow
  input or config.yaml. A missing or unknown visibility always fails;
- the caller supplied a valid self-hosted label;
- the event is `push`, `pull_request` or `workflow_dispatch`;
- the actor and the triggering actor are both on the trusted list;
- for a pull request: its author is on the list and its head repository is the base repository.

`renovate[bot]` is on every non-empty trusted list, so a caller does not name it. The `local-runners:` form
gives each account its own label, and Renovate has none, so there it stays hosted.

Anything else, including missing or malformed input, gives `"ubuntu-latest"`. Accounts compare
case-insensitively, as GitHub logins do. Actor and pull request values are never printed: the only
output is the answer and the name of the first failed condition.

Usage: `python3 -I scripts/select_runner.py`; appends `runs-on=<json>` to the file named by
GITHUB_OUTPUT (or prints it when that is unset).
"""

from __future__ import annotations

import json
import os
import re
import sys

HOSTED = '"ubuntu-latest"'
# `release` is a published GitHub release; its actor is the account that published it (ADR 0002, 2026-12-25).
EVENTS = frozenset({"push", "pull_request", "workflow_dispatch", "release"})
# The Renovate App: every repository takes its version bumps from it (ADR 0002, addendum 2026-12-23).
ALWAYS_TRUSTED = frozenset({"renovate[bot]"})
GATE_ENFORCED = "enforced"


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


def _scalar(text: str) -> str | None:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    elif text[:1] in "\"'" or any(c in text for c in "[]{}#&*!|>%@`"):
        return None
    return text if text and "," not in text else None


def _items(value: str, block: list[str]) -> list[str] | str | None:
    """A flow list, a single scalar, or a block list, or None when it does not fit."""
    value = value.strip()
    if value.startswith("["):
        if not value.endswith("]"):
            return None
        inner = value[1:-1].strip()
        parts = [p for p in inner.split(",")] if inner else []
        items = [_scalar(p) for p in parts]
        return None if any(i is None for i in items) else [i for i in items if i is not None]
    if value:
        return _scalar(value) if not block else None
    items = []
    for line in block:
        stripped = line.strip()
        if not stripped.startswith("- "):
            return None
        item = _scalar(stripped[2:])
        if item is None:
            return None
        items.append(item)
    return items


LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


def _block(lines: list[str], name: str) -> list[str] | None | bool:
    """Body lines of the top-level `name:` block, None when absent, False when it appears twice."""
    starts = [i for i, raw in enumerate(lines) if raw == f"{name}:"]
    if not starts:
        return None
    if len(starts) > 1:
        return False
    body: list[str] = []
    for raw in lines[starts[0] + 1 :]:
        if not raw:
            continue
        if not raw.startswith(" "):
            break
        body.append(raw)
    return body


def _entries(body: list[str], valid) -> dict[str, tuple[str, list[str]]] | None:
    """`key: value` entries at two-space indent, each with its deeper lines; None on any other shape."""
    entries: dict[str, tuple[str, list[str]]] = {}
    current: str | None = None
    for raw in body:
        if raw.startswith("  ") and not raw.startswith("   ") and ":" in raw:
            key, _, value = raw.strip().partition(":")
            if key in entries or not valid(key):
                return None
            entries[key] = (value, [])
            current = key
        elif current is not None and raw.startswith("    "):
            entries[current][1].append(raw)
        else:
            return None
    return entries


def parse_config(text: str) -> dict[str, str]:
    """Values from a config.yaml, or {} when unusable.

    Reads the `runners:` block (two-space indent, `self-hosted` and `trusted-actors`) and the
    `local-runners:` block (`login: label`). Tabs, a repeated block, a repeated or unknown key, a
    login that is not a GitHub login, or any other shape give {}. Keys: TRUSTED_RUNS_ON,
    TRUSTED_ACTORS (JSON), LOCAL_RUNNERS (JSON object, lower-cased login to label).
    """
    lines = [raw.split(" #")[0].rstrip() if not raw.lstrip().startswith("#") else "" for raw in text.splitlines()]
    if any("	" in raw for raw in lines):
        return {}
    out: dict[str, str] = {}
    runners = _block(lines, "runners")
    if runners is False:
        return {}
    if runners is not None:
        entries = _entries(runners, lambda k: k in ("self-hosted", "trusted-actors"))
        if entries is None:
            return {}
        for key, (value, block) in entries.items():
            parsed = _items(value, block)
            if parsed is None:
                return {}
            if key == "self-hosted":
                out["TRUSTED_RUNS_ON"] = json.dumps(parsed)
            elif isinstance(parsed, list):
                out["TRUSTED_ACTORS"] = json.dumps(parsed)
            else:
                return {}
    local = _block(lines, "local-runners")
    if local is False:
        return {}
    if local is not None:
        entries = _entries(local, lambda k: LOGIN.fullmatch(k) is not None)
        if not entries:
            return {}
        mapping: dict[str, object] = {}
        for login, (value, block) in entries.items():
            parsed = _items(value, block)
            if parsed is None or _parse_label(json.dumps(parsed)) is None or login.casefold() in mapping:
                return {}
            mapping[login.casefold()] = parsed
        out["LOCAL_RUNNERS"] = json.dumps(mapping)
    return out


def _config_values(path: str) -> dict[str, str]:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            return parse_config(handle.read())
    except (OSError, UnicodeDecodeError):
        return {}


def _parse_local(raw: str) -> dict[str, str] | None:
    """Lower-cased login to validated label JSON, or None when the map is unusable."""
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or not value:
        return None
    out: dict[str, str] = {}
    for login, label in value.items():
        parsed = _parse_label(json.dumps(label))
        key = str(login).strip().casefold()
        if parsed is None or not key or key in out:
            return None
        out[key] = parsed
    return out


def _visibility_refusal(repo_visibility: str, runner_gate: str) -> str | None:
    """Why this repository may not use self-hosted runners, or None when it may."""
    if repo_visibility == "private":
        return None
    if repo_visibility not in ("public", "internal"):
        return "repository-visibility-unknown"
    return None if runner_gate.casefold() == GATE_ENFORCED else "runner-gate-not-declared"


def _decide_per_actor(
    *,
    event_name: str,
    actor: str,
    triggering_actor: str,
    repo_visibility: str,
    repo: str,
    pr_author: str,
    pr_head_repo: str,
    local_runners: str,
    runner_gate: str,
) -> tuple[str, str]:
    """Each listed account runs on its own label. The owner is the pull request author, else the actor."""
    labels = _parse_local(local_runners)
    if labels is None:
        return HOSTED, "no-valid-self-hosted-label"
    refusal = _visibility_refusal(repo_visibility, runner_gate)
    if refusal:
        return HOSTED, refusal
    if event_name not in EVENTS:
        return HOSTED, "event-not-allowed"
    who = actor.strip().casefold()
    if not who or who not in labels:
        return HOSTED, "actor-not-trusted"
    trig = triggering_actor.strip().casefold()
    if not trig or trig not in labels:
        return HOSTED, "triggering-actor-not-trusted"
    owner = who
    if event_name == "pull_request":
        owner = pr_author.strip().casefold()
        if not owner or owner not in labels:
            return HOSTED, "pr-author-not-trusted"
        if not repo.strip() or pr_head_repo.strip().casefold() != repo.strip().casefold():
            return HOSTED, "pr-head-not-same-repository"
    return labels[owner], "trusted"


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
    local_runners: str = "",
    runner_gate: str = "",
) -> tuple[str, str]:
    """(runs-on JSON, reason). The reason names the failed condition, or is `trusted`."""
    if local_runners.strip():
        return _decide_per_actor(
            event_name=event_name,
            actor=actor,
            triggering_actor=triggering_actor,
            repo_visibility=repo_visibility,
            repo=repo,
            pr_author=pr_author,
            pr_head_repo=pr_head_repo,
            local_runners=local_runners,
            runner_gate=runner_gate,
        )
    label = _parse_label(trusted_runs_on)
    if label is None:
        return HOSTED, "no-valid-self-hosted-label"
    refusal = _visibility_refusal(repo_visibility, runner_gate)
    if refusal:
        return HOSTED, refusal
    if event_name not in EVENTS:
        return HOSTED, "event-not-allowed"
    trusted = _parse_trusted(trusted_actors)
    # Renovate is trusted in private repositories only: a gated public runner's hook refuses it unless named.
    if trusted and repo_visibility.strip().casefold() == "private":
        trusted |= ALWAYS_TRUSTED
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
    from_file = _config_values(env("CONFIG_FILE", ""))
    runs_on = env("TRUSTED_RUNS_ON", "").strip() or from_file.get("TRUSTED_RUNS_ON", "")
    actors_in = env("TRUSTED_ACTORS", "").strip()
    actors = actors_in if actors_in not in ("", "[]") else from_file.get("TRUSTED_ACTORS", "[]")
    local = from_file.get("LOCAL_RUNNERS", "") if actors_in in ("", "[]") else ""
    answer, reason = decide(
        event_name=env("EVENT_NAME", ""),
        actor=env("ACTOR", ""),
        triggering_actor=env("TRIGGERING_ACTOR", ""),
        repo_visibility=env("REPO_VISIBILITY", ""),
        repo=env("REPO", ""),
        pr_author=env("PR_AUTHOR", ""),
        pr_head_repo=env("PR_HEAD_REPO", ""),
        trusted_runs_on=runs_on,
        trusted_actors=actors,
        local_runners=local,
        runner_gate=env("RUNNER_GATE", ""),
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
