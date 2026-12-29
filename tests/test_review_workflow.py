"""Guards on .github/workflows/claude-code-review.yml that no real run can cheaply check.

Each assertion pins a property a reviewer found missing or a rule of the review flow:
the responder's pushes must not be refused as a bot actor, agents must never hold write power
over the verdict or the branch, and every non-green end state must reach a human.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

CALLER = Path(__file__).resolve().parents[1] / "examples" / "caller.yml"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "claude-code-review.yml"


WORKFLOW_TEXT = WORKFLOW.read_text(encoding="utf-8")
_DOC = yaml.safe_load(WORKFLOW_TEXT)
# PyYAML reads the key `on` as the boolean True.
ON_INPUTS = _DOC.get("on", _DOC.get(True))["workflow_call"]["inputs"]


@pytest.fixture(scope="module")
def jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def step(job: dict, step_id: str) -> dict:
    return next(s for s in job["steps"] if s.get("id") == step_id)


def test_review_step_accepts_the_responder_as_a_bot_actor(jobs):
    """Without this the round-2 review fails on the responder's own push and never escalates."""
    allowed = step(jobs["claude-review"], "claude-review")["with"]["allowed_bots"]
    # The caller's `allowed-bots` input only ADDS bots: the responder login is in both branches of the expression.
    assert allowed.count("inputs.responder-bot-login") == 2
    assert "inputs.allowed-bots" in allowed
    assert "'*'" not in allowed
    # and the input's default is the responder App every existing caller already uses
    assert ON_INPUTS["responder-bot-login"]["default"] == "ci-review-responder"


def allowed_bots_for(expression: str, responder: str, extra: str) -> set[str]:
    """Evaluate the one shape of GitHub expression the workflow uses for its bot list."""
    match = re.fullmatch(
        r"\$\{\{ inputs\.allowed-bots && format\('([^']+)', inputs\.responder-bot-login, inputs\.allowed-bots\)"
        r" \|\| format\('([^']+)', inputs\.responder-bot-login\) \}\}",
        expression,
    )
    assert match, f"unexpected allowed_bots expression: {expression}"
    with_extra, without_extra = match.groups()
    return set((with_extra if extra else without_extra).format(responder, extra).split(","))


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ("", {"ci-review-responder", "renovate"}),
        ("my-dispatcher", {"ci-review-responder", "renovate", "my-dispatcher"}),
    ],
)
def test_renovate_is_always_allowed_and_an_unlisted_bot_is_not(jobs, extra, expected):
    """Every consumer gets pin bumps from Renovate, so no caller should have to remember to list it."""
    expression = step(jobs["claude-review"], "claude-review")["with"]["allowed_bots"]
    allowed = allowed_bots_for(expression, "ci-review-responder", extra)
    assert allowed == expected
    assert "some-other-bot" not in allowed
    assert "*" not in allowed


def test_every_claude_code_action_step_allows_the_same_bots(jobs):
    """The responder runs on the same PR, so the same bot actor triggers it (issue #100).

    A bot-opened PR whose round-1 review asks for changes must reach the responder; a list that
    differs between the two steps lets the review run and then refuses the fix round.
    """
    lists = {
        (job_id, s.get("id")): s.get("with", {}).get("allowed_bots")
        for job_id, job in jobs.items()
        for s in job.get("steps", [])
        if "anthropics/claude-code-action@" in s.get("uses", "")
    }
    assert {("claude-review", "claude-review"), ("respond", "respond-agent")} <= lists.keys()
    assert len(set(lists.values())) == 1, f"allowed_bots differs between claude-code-action steps: {lists}"


def test_allowed_bots_is_an_input_that_defaults_to_no_extra_bots():
    """A bot that opens or pushes PRs (e.g. the issue dispatcher) must be listed or its review fails to start."""
    assert ON_INPUTS["allowed-bots"]["default"] == ""


def test_the_responder_commit_author_comes_from_the_inputs_not_a_hardcoded_id(jobs):
    w = step(jobs["respond"], "respond-agent")["with"]
    assert w["bot_name"] == "${{ format('{0}[bot]', inputs.responder-bot-login) }}"
    assert w["bot_id"] == "${{ inputs.responder-bot-id }}"
    assert ON_INPUTS["responder-bot-id"]["default"] == "355840606"
    assert "355840606" not in WORKFLOW_TEXT.replace('default: "355840606"', "")


@pytest.mark.parametrize(("job", "step_id"), [("claude-review", "agent-token"), ("respond", "agent-token")])
def test_agent_tokens_cannot_write_contents_or_statuses(jobs, job, step_id):
    perms = {k for k, v in step(jobs[job], step_id)["with"].items() if k.startswith("permission-")}
    assert "permission-statuses" not in perms or step(jobs[job], step_id)["with"]["permission-statuses"] == "read"
    assert step(jobs[job], step_id)["with"].get("permission-contents") == "read"


def test_only_the_push_and_merge_tokens_can_write_contents(jobs):
    """Two writers: the push token (commits the fix) and the auto-merge token (arms and disarms auto-merge)."""
    writers = {
        (name, s["id"])
        for name, job in jobs.items()
        for s in job["steps"]
        if s.get("with", {}).get("permission-contents") == "write"
    }
    assert writers == {("push", "push-token"), ("report", "merge-token")}


def test_the_report_job_has_no_agent_step_and_the_merge_token_reaches_only_the_auto_merge_calls(jobs):
    report = jobs["report"]
    assert not any("claude-code-action" in str(s.get("uses", "")) for s in report["steps"])
    holders = {
        s["name"]
        for s in report["steps"]
        if "steps.merge-token.outputs.token" in str(s.get("env", {}))
    }
    # Only the report step and the carry step pass the token, and only to the auto-merge script calls.
    assert holders == {"Report the round on the PR", "Carry the verdict to the new head"}
    for name in holders:
        s = next(x for x in report["steps"] if x.get("name") == name)
        assert 'GH_TOKEN="$MERGE_TOKEN" GH_REPO=' in s["run"]
        assert s["run"].count("MERGE_TOKEN") == 1  # the one auto-merge call, not the labels, statuses or comments


def test_agent_steps_never_see_the_writer_tokens(jobs):
    """The verdict writer and push tokens come after the agent step and are not passed to it."""
    for job_name, agent_id in (
        ("claude-review", "claude-review"),
        ("respond", "respond-agent"),
    ):
        if job_name == "respond":  # the push token lives in another job entirely
            assert not any("push-token" in str(x) or "writer-token" in str(x) for x in jobs[job_name]["steps"])
            continue
        steps = jobs[job_name]["steps"]
        agent_index = next(i for i, s in enumerate(steps) if s.get("id") == agent_id)
        later_ids = {s.get("id") for s in steps[agent_index + 1 :]}
        earlier_ids = {s.get("id") for s in steps[:agent_index]}
        assert not ({"writer-token", "push-token"} & earlier_ids)
        assert {"writer-token", "push-token"} & later_ids
        agent_with = steps[agent_index]["with"]
        assert "writer-token" not in str(agent_with) and "push-token" not in str(agent_with)


@pytest.mark.parametrize("job_name", ["claude-review", "respond"])
def test_keys_are_cleared_before_the_agent_runs(jobs, job_name):
    steps = jobs[job_name]["steps"]
    agent_index = next(i for i, s in enumerate(steps) if s.get("id") in ("claude-review", "respond-agent"))
    clearing = [i for i, s in enumerate(steps[:agent_index]) if "PRIVATE_KEY" in s.get("run", "")]
    assert clearing, "no step clears the app keys before the agent step"


def test_respond_only_runs_for_a_round_one_changes_requested(jobs):
    cond = " ".join(str(jobs["respond"]["if"]).split())
    assert cond == (
        "${{ needs.claude-review.outputs.outcome == 'changes-requested'"
        " && inputs.push-runs-on != ''"
        " && inputs.push-runs-on != inputs.runs-on }}"
    )


def test_report_runs_after_every_review_that_ran(jobs):
    """Every run ends with one orchestrator report: approved, pending, tooling failure or needs-human."""
    assert " ".join(str(jobs["report"]["if"]).split()) == (
        "${{ !cancelled() && (needs.claude-review.result != 'skipped' || needs.gate.outputs.carried != '') }}"
    )
    assert jobs["report"]["needs"] == ["gate", "claude-review", "respond", "push"]
    assert "escalate" not in jobs


def test_only_the_report_job_holds_the_orchestrator_key(jobs):
    """The orchestrator writes the status and the label, so no agent may share its job."""
    holders = [
        name for name, job in jobs.items() for s in job["steps"] if "CI_REVIEW_ORCHESTRATOR" in str(s.get("with", {}))
    ]
    assert set(holders) == {"report"}  # the fetch and mint steps are all in the job with no agent
    assert not any("claude-code-action" in str(s.get("uses", "")) for s in jobs["report"]["steps"])


def test_only_the_orchestrator_writes_the_verdict_label_and_loop_comment(jobs):
    """One identity runs the loop: no other job sets a final status, edits labels or posts round comments."""
    for name, job in jobs.items():
        for s in job["steps"]:
            run = s.get("run", "")
            if name == "report":
                continue
            assert "needs-human" not in run, (name, s.get("name"))
            assert "Review loop" not in run, (name, s.get("name"))
            if "statuses/" in run:
                assert "state=pending" in run and "github.token" in str(s.get("env", {})), (name, s.get("name"))


def _report_script(jobs: dict) -> str:
    return next(s for s in jobs["report"]["steps"] if s.get("name") == "Report the round on the PR")["run"]


def test_the_orchestrator_posts_one_new_comment_per_run(jobs):
    """Each run's line sits right after that run's review, so the timeline reads in workflow order.

    No editing an earlier comment (it stayed where it was first posted, above every later review).
    """
    script = _report_script(jobs)
    assert script.count('"repos/$REPO/issues/$PR_NUMBER/comments" -f body=') == 1
    assert "-X PATCH" not in script
    assert "issues/comments/" not in script


def test_the_mention_rides_in_that_same_comment(jobs):
    """A needs-human run pings in its own round comment, not in a second one."""
    script = _report_script(jobs)
    assert '[ "$ping" = yes ]' in script
    assert "@${OWNER}" in script
    assert script.index("@${OWNER}") < script.index('"repos/$REPO/issues/$PR_NUMBER/comments" -f body=')


def test_the_review_job_cannot_write_pull_requests_with_github_token(jobs):
    assert jobs["claude-review"]["permissions"] == {
        "contents": "read",
        "statuses": "write",
    }


def test_a_responder_that_never_reached_its_push_is_reported_as_failed(jobs):
    """An empty `pushed` would read as "pushed nothing" and wrongly ping a human.

    The push step always sets `pushed` when it runs, so after a changes-requested verdict an empty
    value means `respond` crashed, or never started because the review job failed: tooling.
    """
    env = next(s for s in jobs["report"]["steps"] if s.get("name") == "Report the round on the PR")["env"]
    assert env["PUSHED"] == (
        "${{ (needs.claude-review.outputs.outcome == 'changes-requested'"
        " && (inputs.push-runs-on == '' || inputs.push-runs-on == inputs.runs-on)"
        " && 'unconfigured') || needs.push.outputs.pushed || needs.respond.outputs.pushed"
        " || (needs.claude-review.outputs.outcome == 'changes-requested' && 'failed' || '') }}"
    )


def test_a_failed_post_does_not_fail_the_review_job(jobs):
    """The verdict is already set; a posting error must not skip the responder."""
    assert step(jobs["claude-review"], "post-review").get("continue-on-error") is True


def test_round_two_only_follows_a_responder_push(jobs):
    prior = step(jobs["claude-review"], "verdict")["env"]["PRIOR"]
    assert prior == "${{ github.event.sender.login == format('{0}[bot]', inputs.responder-bot-login) && '1' || '0' }}"


def test_the_responders_push_does_not_cancel_the_run_that_pushed(jobs):
    """Otherwise the new run cancels the old one before its report job logs the push."""
    # A reusable workflow cannot set workflow-level concurrency; the example caller owns it.
    caller = yaml.safe_load(CALLER.read_text(encoding="utf-8"))
    assert caller["concurrency"]["cancel-in-progress"] == (
        "${{ github.event.sender.login != 'ci-review-responder[bot]' }}"
    )


def test_reviewer_agent_cannot_post_or_approve_reviews(jobs):
    """Read-only on pull requests, and no `gh pr review` tool: it cannot run `--approve`."""
    assert step(jobs["claude-review"], "agent-token")["with"]["permission-pull-requests"] == "read"
    tools = step(jobs["claude-review"], "claude-review")["with"]["claude_args"]
    assert "gh pr review" not in tools


def test_the_workflow_posts_the_review_as_a_comment_with_the_report_link(jobs):
    """The agent writes the review to a file; a later step posts it, comment-only, link included."""
    steps = jobs["claude-review"]["steps"]
    ids = [s.get("id") for s in steps]
    assert ids.index("post-review") > ids.index("claude-review")
    assert ids.index("post-review") > ids.index("upload")  # the artifact URL exists by then
    post = step(jobs["claude-review"], "post-review")
    assert post["env"]["GH_TOKEN"] == "${{ steps.writer-token.outputs.token }}"
    assert "--comment" in post["run"]
    assert "--approve" not in post["run"] and "--request-changes" not in post["run"]
    assert "REPORT_URL" in post["run"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "gh pr comment" not in runs
    assert "reviews/$id" not in runs  # no editing a posted review (it duplicated the link on re-runs)


def test_encoded_push_token_is_masked_before_use(jobs):
    """create-github-app-token masks the raw token only; its base64 form must be masked too."""
    script = step(jobs["push"], "push")["run"]
    assert 'echo "::add-mask::$b64"' in script
    assert script.index("::add-mask::") < script.index("extraheader")


def test_push_step_never_forces_and_pushes_from_the_verified_fresh_repo(jobs):
    """What the guards, size cap and scans do is tested with real bundles in test_verify_fix_bundle.py."""
    script = step(jobs["push"], "push")["run"]
    assert "--force" not in script and " -f " not in script and "+refs" not in script
    assert "core.hooksPath=/dev/null" in script  # nothing the agent wrote under .git/ runs with the token
    assert 'git -C "$CLEAN"' in script and "refs/heads/fix:refs/heads/$BRANCH" in script
    assert step(jobs["push"], "push")["env"]["CLEAN"] == "${{ steps.verify.outputs.clean }}"
    checkout = next(s for s in jobs["push"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout"))
    assert checkout["with"]["persist-credentials"] is False


def test_the_verifier_comes_from_the_pinned_tooling_not_the_agents_workspace(jobs):
    """The agent edits the workspace; reading the verifier or guards from there would let it disarm them."""
    verify = step(jobs["push"], "verify")
    assert verify["run"].strip() == (
        'bash "$TOOLING/scripts/verify-fix-bundle.sh" "$BUNDLE" "$REVIEWED_SHA" "$BRANCH" "$GITHUB_WORKSPACE"'
    )
    assert verify["env"]["BUNDLE"] == "${{ runner.temp }}/in/fix.bundle"
    assert verify["env"]["BRANCH"] == "${{ github.event.pull_request.head.ref }}"
    assert verify["env"]["REVIEWED_SHA"] == "${{ github.event.pull_request.head.sha }}"
    for s in jobs["push"]["steps"]:
        assert 'bash "$GITHUB_WORKSPACE' not in s.get("run", "")


def test_nothing_is_pushed_unless_the_verify_step_passed_and_said_ready(jobs):
    """The verify step may not be soft-failed, and it runs before any token exists in the job."""
    steps = jobs["push"]["steps"]
    ids = [s.get("id") for s in steps]
    verify = step(jobs["push"], "verify")
    assert "continue-on-error" not in verify and "if" not in verify
    assert "|| true" not in verify["run"] and "set +e" not in verify["run"]
    assert ids.index("verify") < ids.index("push-token") < ids.index("push")
    assert step(jobs["push"], "push")["if"] == "${{ steps.verify.outputs.ready == 'true' }}"


def test_the_responder_cannot_run_docker_or_deploy(jobs):
    """AGENTS.md: never bare `docker compose up`; deploy only through deploy.sh. The agent gets neither."""
    for job, step_id in (
        ("claude-review", "claude-review"),
        ("respond", "respond-agent"),
    ):
        tools = step(jobs[job], step_id)["with"]["claude_args"]
        assert "docker" not in tools and "deploy" not in tools and "curl" not in tools


def test_review_is_opt_in_and_skips_drafts_and_forks(jobs):
    cond = jobs["claude-review"]["if"]
    # Opt-in is the caller's gate (the example caller), not this workflow's.
    caller = yaml.safe_load(CALLER.read_text(encoding="utf-8"))
    assert "vars.CI_CODE_REVIEWER_ENABLED != 'false'" in caller["jobs"]["review"]["if"]
    assert "== 'true'" not in caller["jobs"]["review"]["if"]
    assert "!github.event.pull_request.draft" in cond
    assert "github.event.pull_request.head.repo.full_name == github.repository" in cond


def test_exactly_one_workflow_reviews_pull_requests():
    """The generic code-review plugin run was replaced, not kept beside this one."""
    workflows = WORKFLOW.parent
    reviewers = [
        w.name
        for w in sorted(workflows.glob("*.yml"))
        if "code-review@claude-code-plugins" in w.read_text(encoding="utf-8")
    ]
    assert reviewers == []


def test_reviewer_token_can_read_ci_but_not_write_statuses(jobs):
    """`gh pr checks` needs checks, actions and statuses read; none of them may be write."""
    w = step(jobs["claude-review"], "agent-token")["with"]
    assert w["permission-checks"] == "read"
    assert w["permission-actions"] == "read"
    assert w["permission-statuses"].split()[0] == "read"


def test_no_literal_backslash_n_in_run_scripts(jobs):
    r"""A literal `\n` typed where a line break was meant turns `git ... \n push` into `git ... n push`.

    Only printf format strings may contain it.
    """
    backslash_n = "\\" + "n"
    for name, job in jobs.items():
        for s in job["steps"]:
            for line in s.get("run", "").splitlines():
                assert backslash_n not in line or "printf" in line, (
                    name,
                    s.get("name"),
                    line,
                )


# ---- review-loop hardening (independent review of #508) -------------------------------------------


def _rules(job: dict, step_id: str, flag: str = "--allowedTools") -> list[str]:
    args = step(job, step_id)["with"]["claude_args"]
    match = re.search(rf'{flag} "([^"]*)"', args)
    assert match, flag
    return re.findall(r"[A-Za-z]+(?:\([^)]*\))?", match.group(1))


def _matches(rule: str, command: str) -> bool:
    """Claude Code's documented Bash matching: no `*` is an exact command, `*` is any text (spaces too)."""
    inner = rule[len("Bash(") : -1]
    if inner.endswith(":*"):
        inner = inner[:-2] + " *"
    return re.fullmatch(".*".join(re.escape(part) for part in inner.split("*")), command) is not None


ATTACKS = [
    "git fetch --upload-pack='sh -c \"echo PWNED > pwned.txt\" #' .",
    "git fetch origin main",
    "git diff --output=out.txt",
    "git diff origin/main...HEAD --output=out.txt",
    "git diff --ext-diff",
    "git diff -c core.pager=sh",
    "git log --output=x",
    "git log --exec-path=/tmp",
    "git show --output=x HEAD",
    "git status --output=x",
    "git show HEAD",
]


@pytest.mark.parametrize(
    ("job", "step_id"),
    [("claude-review", "claude-review"), ("respond", "respond-agent")],
)
@pytest.mark.parametrize("attack", ATTACKS)
def test_no_allowlist_rule_admits_a_git_flag_injection(jobs, job, step_id, attack):
    """`git diff:*` admitted `--output=FILE` and `git fetch:*` admitted `--upload-pack=CMD` (command execution)."""
    bash_rules = [r for r in _rules(jobs[job], step_id) if r.startswith("Bash(")]
    assert [r for r in bash_rules if _matches(r, attack)] == []


@pytest.mark.parametrize(
    ("job", "step_id"),
    [("claude-review", "claude-review"), ("respond", "respond-agent")],
)
def test_git_read_rules_are_exact_commands_and_fetch_is_gone(jobs, job, step_id):
    for rule in _rules(jobs[job], step_id):
        if re.match(r"Bash\(git (diff|log|show|status|fetch|pull|push|config|remote)", rule):
            assert "*" not in rule, rule
        assert not rule.startswith(("Bash(git fetch", "Bash(git show", "Bash(git push", "Bash(git config"))


def test_the_only_wildcard_git_rules_are_the_pathspec_and_message_forms(jobs):
    wild = [r for r in _rules(jobs["respond"], "respond-agent") if r.startswith("Bash(git") and "*" in r]
    assert sorted(wild) == ["Bash(git add -- *)", "Bash(git commit -m *)"]
    assert not [r for r in _rules(jobs["claude-review"], "claude-review") if r.startswith("Bash(git") and "*" in r]


def test_responder_writes_are_scoped_to_the_workspace_and_never_touch_git_internals(
    jobs,
):
    """Bare `Write`/`Edit` could reach $GITHUB_ENV, $GITHUB_PATH, runner temp, the home dir and .git/hooks."""
    allowed = _rules(jobs["respond"], "respond-agent")
    assert "Write" not in allowed and "Edit" not in allowed
    assert "Write(/${{ github.workspace }}/**)" in allowed and "Edit(/${{ github.workspace }}/**)" in allowed
    denied = _rules(jobs["respond"], "respond-agent", "--disallowedTools")
    assert "Write(/${{ github.workspace }}/.git/**)" in denied and "Edit(/${{ github.workspace }}/.git/**)" in denied


def test_reviewer_writes_stay_scoped_to_the_review_folder(jobs):
    allowed = _rules(jobs["claude-review"], "claude-review")
    assert "Write" not in allowed and "Edit" not in allowed
    scoped = [r for r in allowed if r.startswith(("Write(", "Edit("))]
    assert scoped and all("/review/**" in r for r in scoped)


def test_the_push_runs_in_its_own_job_with_no_agent(jobs):
    """The contents:write token must not be minted in the job (and env) where an agent ran code."""
    assert "push" in jobs and jobs["push"]["needs"] == "respond"
    assert not any("claude-code-action" in str(s.get("uses", "")) for s in jobs["push"]["steps"])
    for name, job in jobs.items():
        if name != "push":
            assert not any(s.get("id") == "push-token" for s in job["steps"])
    assert jobs["push"]["permissions"] == {"contents": "read"}


def test_the_push_job_gets_the_agents_commits_only_as_a_validated_bundle(jobs):
    """Artifact in, validated, never executed: the push job never checks out or runs agent files."""
    respond_runs = " ".join(s.get("run", "") for s in jobs["respond"]["steps"])
    assert "bundle create" in respond_runs and "core.hooksPath=/dev/null" in respond_runs
    uploads = [s for s in jobs["respond"]["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact")]
    assert uploads and all(s["with"]["path"].endswith(".bundle") for s in uploads)
    steps = jobs["push"]["steps"]
    assert any(str(s.get("uses", "")).startswith("actions/download-artifact") for s in steps)
    ids = [s.get("id") for s in steps]
    download = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/download-artifact"))
    assert download < ids.index("verify")
    script = step(jobs["push"], "verify")["run"]
    assert 'bash "$GITHUB_WORKSPACE' not in script


# Every secret the loop is allowed to hold. A new name must be added here on purpose.
KNOWN_SECRETS = {
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CI_CODE_REVIEWER_APP_ID",
    "CI_CODE_REVIEWER_PRIVATE_KEY",
    "CI_REVIEW_RESPONDER_APP_ID",
    "CI_REVIEW_RESPONDER_PRIVATE_KEY",
    "CI_REVIEW_ORCHESTRATOR_APP_ID",
    "CI_REVIEW_ORCHESTRATOR_PRIVATE_KEY",
}


def test_every_infisical_fetch_names_exactly_one_known_secret(jobs):
    """A path fetch exports every secret under /github or /claude; a new one would land in the agent env."""
    fetched = []
    for name, job in jobs.items():
        for s in job["steps"]:
            if str(s.get("uses", "")).startswith("Infisical/secrets-action"):
                secret = s["with"].get("secret-name")
                assert secret, (
                    name,
                    s.get("name"),
                    "fetches a whole path; use secret-name",
                )
                assert "recursive" not in s["with"]
                fetched.append(secret)
    assert fetched
    assert set(fetched) <= KNOWN_SECRETS


def test_agent_jobs_fetch_only_what_their_agent_needs(jobs):
    for job, app in (
        ("claude-review", "CI_CODE_REVIEWER"),
        ("respond", "CI_REVIEW_RESPONDER"),
    ):
        agent_at = next(i for i, s in enumerate(jobs[job]["steps"]) if "claude-code-action" in str(s.get("uses", "")))
        before = [
            s["with"]["secret-name"]
            for s in jobs[job]["steps"][:agent_at]
            if str(s.get("uses", "")).startswith("Infisical")
        ]
        assert sorted(before) == sorted(["CLAUDE_CODE_OAUTH_TOKEN", f"{app}_APP_ID", f"{app}_PRIVATE_KEY"])
        clearing = next(s for s in jobs[job]["steps"][:agent_at] if "PRIVATE_KEY" in s.get("run", ""))["run"]
        assert f"{app}_PRIVATE_KEY=" in clearing and f"{app}_APP_ID=" in clearing
        # The named clears AND a pattern clear: a secret an action leaves in the env by mistake
        # (finding 1 of the #509 review) must still be blanked before the agent runs.
        assert "compgen -e" in clearing and "_(PRIVATE_KEY|APP_ID)$" in clearing


def test_secret_name_is_only_used_with_an_action_version_that_supports_it(jobs):
    """secrets-action ignores `secret-name` before v1.0.17 and silently exports the whole path."""
    pins = {
        s["uses"]
        for job in jobs.values()
        for s in job["steps"]
        if str(s.get("uses", "")).startswith("Infisical/secrets-action")
    }
    assert pins
    for uses in pins:
        _, ref = uses.split("@")
        assert re.fullmatch(r"[0-9a-f]{40}", ref), f"pin the action by commit SHA: {uses}"
    text = WORKFLOW.read_text(encoding="utf-8")
    versions = re.findall(r"Infisical/secrets-action@[0-9a-f]{40} # v(\d+)\.(\d+)\.(\d+)", text)
    assert versions and all(tuple(map(int, v)) >= (1, 0, 17) for v in versions)


def test_the_push_job_never_runs_on_the_agents_runner(jobs):
    """A persistent self-hosted runner container persists between jobs: an agent could plant git or a gitconfig.

    So the push job's label is its own input with no default (set it to
    '"ubuntu-latest"' for GitHub-hosted, or to a dedicated runner). It may never fall back to `runs-on`.
    """
    runs_on = jobs["push"]["runs-on"]
    assert "inputs.push-runs-on" in runs_on and "inputs.runs-on" not in runs_on, runs_on


def test_the_orchestrator_key_is_still_only_in_the_report_job(jobs):
    names = {n for n, job in jobs.items() for s in job["steps"] if "ORCHESTRATOR" in str(s.get("with", {}))}
    assert names == {"report"}


def test_tooling_is_never_checked_out_with_actions_checkout_outside_the_workspace(jobs):
    """actions/checkout rejects a path outside the workspace, so a caller run died in setup.

    The tooling is fetched by hand into the runner temp dir (also keeps it out of the agent's
    writable workspace), in every job that uses it, with the path defined once per job.
    """
    for name, job in jobs.items():
        for s in job["steps"]:
            if str(s.get("uses", "")).startswith("actions/checkout"):
                assert "ci-tooling" not in str(s.get("with", {})), name
                assert "runner.temp" not in str(s.get("with", {}).get("path", "")), name
        runs = [s for s in job["steps"] if s.get("name") == "Locate the tooling"]
        if any("$TOOLING" in str(s.get("run", "")) for s in job["steps"]):
            assert len(runs) == 1, name
            run = runs[0]["run"]
            assert run.count("ci-tooling") == 1 and 'echo "TOOLING=$tooling" >> "$GITHUB_ENV"' in run
            assert "fetch -q --depth 1" in run and "persist" not in run


def test_the_gate_reads_statuses_only_and_the_review_waits_for_it(jobs):
    assert jobs["gate"]["permissions"] == {"contents": "read", "statuses": "read", "pull-requests": "read"}
    assert jobs["claude-review"]["needs"] == "gate"
    condition = " ".join(str(jobs["claude-review"]["if"]).split())
    # The skip clause is added to the draft and fork clauses, never in place of them. The base is
    # classified by the gate (tests/test_stack_scope.py), so it is not a clause here.
    for clause in (
        "needs.gate.outputs.skip != 'true'",
        "!github.event.pull_request.draft",
        "github.event.pull_request.head.repo.full_name == github.repository",
        "always()",
    ):
        assert clause in condition, clause
    assert condition.count("&&") == 4 and "||" not in condition
    assert not any("claude-code-action" in str(s.get("uses", "")) for s in jobs["gate"]["steps"])


def test_a_gate_failure_cannot_skip_the_review(jobs):
    """The decide step fails open: skip is written false first and true only on a decided skip."""
    decide = step(jobs["gate"], "decide")
    assert decide["continue-on-error"] is True
    run = decide["run"]
    assert run.index("skip=false") < run.index("skip=true")
    assert "review-skip.sh" in run and "github.run_attempt" in str(decide["env"])


def test_a_skipped_review_leaves_the_later_jobs_and_the_verdict_alone(jobs):
    """Skipped claude-review means no outcome output: respond and push do not run, report skips."""
    assert "outputs.outcome == 'changes-requested'" in str(jobs["respond"]["if"])
    assert "has_bundle == 'true'" in str(jobs["push"]["if"])
    assert "needs.claude-review.result != 'skipped'" in str(jobs["report"]["if"])
    writers = [n for n, j in jobs.items() for s in j["steps"] if "context=review-verdict" in str(s.get("run", ""))]
    assert "gate" not in writers


def test_the_orchestrator_login_input_defaults_to_the_orchestrator_app():
    assert ON_INPUTS["orchestrator-bot-login"]["default"] == "ci-review-orchestrator"


def test_the_gate_carries_a_verdict_but_only_report_sets_it(jobs):
    """The gate decides (read-only token, no model); the orchestrator in `report` is the only writer."""
    gate = jobs["gate"]
    carry = step(gate, "carry")
    assert carry["continue-on-error"] is True
    assert "review-carry.sh" in carry["run"] and "github.run_attempt" in str(carry["env"])
    assert carry["run"].index('echo "carried="') < carry["run"].index("carried=$carried")
    assert "statuses/" not in carry["run"] and "state=success" not in carry["run"]
    assert "carry.outputs.carried" in str(gate["outputs"]["skip"]) and "decide.outputs.skip" in str(gate["outputs"]["skip"])
    report_carry = next(s for s in jobs["report"]["steps"] if s.get("name") == "Carry the verdict to the new head")
    assert "needs.gate.outputs.carried != ''" in report_carry["if"] and "steps.orchestrator-token" in str(report_carry["env"])
    assert "state=success" in report_carry["run"] and "Carried from" in report_carry["run"]
    # A carried verdict never overrides a review that ran.
    assert "needs.claude-review.result == 'skipped'" in report_carry["if"]
    # The round report is for a review that ran.
    round_step = next(s for s in jobs["report"]["steps"] if s.get("name") == "Report the round on the PR")
    assert "needs.claude-review.result != 'skipped'" in round_step["if"]


# ---- the reviewer is on by default; only CI_CODE_REVIEWER_ENABLED=false turns it off -------------------

REVIEW_GATE = (
    "${{ vars.CI_CODE_REVIEWER_ENABLED != 'false' && "
    "(github.event.action != 'edited' || github.event.changes.base != null) }}"
)


@pytest.mark.parametrize("path", ["examples/caller.yml", ".github/workflows/review.yml"])
def test_the_caller_gate_is_on_unless_the_variable_is_false(path):
    """Unset, 'true' or any other value runs the review; only 'false' skips it. `edited` is unchanged."""
    root = Path(__file__).resolve().parents[1]
    gate = yaml.safe_load((root / path).read_text(encoding="utf-8"))["jobs"]["review"]["if"]
    assert gate == REVIEW_GATE


def test_this_public_repository_uses_its_own_runners_only_for_trusted_actors():
    """The self-hosted trust gate refuses a bot on a public repository, so Renovate PRs went unreviewed (#175)."""
    root = Path(__file__).resolve().parents[1]
    review = yaml.safe_load((root / ".github/workflows/review.yml").read_text(encoding="utf-8"))["jobs"]["review"]
    trusted = "contains(fromJSON(vars.CI_TRUSTED_ACTORS || '[]'), github.{})"
    assert review["with"]["runs-on"] == (
        "${{ "
        + trusted.format("actor")
        + " && "
        + trusted.format("triggering_actor")
        + """ && vars.CI_RUNS_ON || '"ubuntu-latest"' }}"""
    )


# ---- an empty Infisical input fails early and by name (issue #77) ------------------------------------

CHECK_STEP = "Check the secret store settings"
CHECK_VARS = {
    "DOMAIN": "infisical-domain",
    "SLUG": "infisical-project-slug",
    "CLIENT_ID": "INFISICAL_CLIENT_ID",
    "CLIENT_SECRET": "INFISICAL_CLIENT_SECRET",
}
SENTINEL = "sentinel-value-must-not-print"


def uses_infisical(job: dict) -> bool:
    return any("Infisical/secrets-action@" in s.get("uses", "") for s in job["steps"])


def test_every_job_that_fetches_from_infisical_checks_its_inputs_first(jobs):
    fetching = {name for name, job in jobs.items() if uses_infisical(job)}
    assert fetching == {"claude-review", "respond", "push", "report"}
    for name in fetching:
        steps = jobs[name]["steps"]
        names = [s.get("name") for s in steps]
        assert CHECK_STEP in names, name
        first_fetch = next(i for i, s in enumerate(steps) if "Infisical/secrets-action@" in s.get("uses", ""))
        assert names.index(CHECK_STEP) < first_fetch
    names = [s.get("name") for s in jobs["claude-review"]["steps"]]
    assert names.index(CHECK_STEP) < names.index("Mark review-verdict pending")


def test_the_check_takes_values_through_env_and_never_expands_them_in_the_script(jobs):
    for name in ("claude-review", "respond", "push", "report"):
        s = next(x for x in jobs[name]["steps"] if x.get("name") == CHECK_STEP)
        assert "${{" not in s["run"], "an expression inside run: is shell injection"
        assert s["env"] == {
            "DOMAIN": "${{ inputs.infisical-domain }}",
            "SLUG": "${{ inputs.infisical-project-slug }}",
            "CLIENT_ID": "${{ secrets.INFISICAL_CLIENT_ID }}",
            "CLIENT_SECRET": "${{ secrets.INFISICAL_CLIENT_SECRET }}",
        }
        assert "if" not in s, "the check must not be conditional, or a fork or dependabot run changes state"


def run_check(jobs, **empty) -> subprocess.CompletedProcess:
    s = next(x for x in jobs["claude-review"]["steps"] if x.get("name") == CHECK_STEP)
    env = {k: v for k, v in os.environ.items() if k not in CHECK_VARS}
    env.update({k: ("" if k in empty else SENTINEL) for k in CHECK_VARS})
    return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", s["run"]], env=env, capture_output=True, text=True, check=False)


def test_the_check_passes_when_every_input_is_set(jobs):
    proc = run_check(jobs)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "::error" not in proc.stdout


@pytest.mark.parametrize("empty", list(CHECK_VARS))
def test_the_check_fails_naming_only_the_empty_input_and_never_printing_values(jobs, empty):
    proc = run_check(jobs, **{empty: True})
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1, out
    assert "::error::" in out
    assert CHECK_VARS[empty] in out
    assert "set-up-ci-flows" in out
    assert SENTINEL not in out
    for other, label in CHECK_VARS.items():
        if other != empty:
            assert label not in out


def test_the_check_names_every_empty_input_at_once(jobs):
    proc = run_check(jobs, DOMAIN=True, CLIENT_SECRET=True)
    out = proc.stdout
    assert proc.returncode == 1
    assert "infisical-domain" in out and "INFISICAL_CLIENT_SECRET" in out
    assert "infisical-project-slug" not in out and "INFISICAL_CLIENT_ID" not in out


def test_the_check_adds_no_new_run_on_forks_or_drafts(jobs):
    """It is a step in jobs that already skip forks and drafts, so a fork PR stays skipped, not failed."""
    cond = jobs["claude-review"]["if"]
    assert "head.repo.full_name == github.repository" in cond and "!github.event.pull_request.draft" in cond
    assert not uses_infisical(jobs["gate"])
