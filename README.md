# ci-workflows

Reusable GitHub Actions workflows for an agentic software factory: the **Claude code-review loop**, an
**issue dispatcher** that starts agents on ready issues, and a **ready-when-green** gate. Each is a
`workflow_call` workflow you pin by commit SHA; nothing here names a host, an account or a secret store.
See [Factory pieces](#factory-pieces) for the rest.

Also here: the public-repo **guards** ([docs/guards.md](docs/guards.md)), **Python CI for uv
projects**, a reusable lint and test workflow plus base pre-commit and ruff configs
([docs/python-ci.md](docs/python-ci.md), scaffold in [`examples/python-uv-repo/`](examples/python-uv-repo)),
and **continuous-deployment**, which promotes a green commit to a `deploy` branch
([docs/infra-deploy.md](docs/infra-deploy.md)).

A shared **Renovate preset** bumps a consumer's `uses`, `tooling-ref` and pre-commit `rev` pins to one commit
in one pull request ([docs/renovate.md](docs/renovate.md)).

And four **docs hooks** for repositories that publish documentation: internal references, links to
private trackers, Python samples whose imports don't resolve, and a missing LF `.gitattributes`
([docs/docs-hooks.md](docs/docs-hooks.md)).

A generated **primitives index** (`.agents/primitives.json`) lists what a child can inherit ([docs/primitives.md](docs/primitives.md)). `scripts/find_upstream.py` searches it, and the `find-upstream` skill says what to do with a hit ([docs/find-upstream.md](docs/find-upstream.md)).

A pull request gets an independent review from a reviewer agent. If the reviewer asks for changes,
a responder agent may push small fixes to the PR branch, and the PR is reviewed once more. The loop
ends **green** (ready to merge) or **red** with a `needs-human` label. See the header of
[`claude-code-review.yml`](.github/workflows/claude-code-review.yml) for the full flow.

> **Status: v0, run live in this repository.** The `ci-code-reviewer` App reviews this repository's own
> pull requests with this loop (for example #103, #107, #108 and #111). The onboarding wizard
> (`scripts/onboard-review-loop.sh`) has only been run against a stand-in `gh`, never a live
> repository. The scripts and the workflow's structure are covered by
> tests (`tests/`). Try it on a test repository before relying on it.

## Use it from a repository

**Start with the [`set-up-ci-flows`](skills/set-up-ci-flows/SKILL.md) skill.** It is the one path: it names
each agent and the switch that turns it on, marks which steps an agent or script can do and which only
the owner can, and ends with a check that a real review happened
(`scripts/check-ci-setup.sh OWNER/NAME`). Connecting the secrets manager is its own skill,
[`connect-secrets-manager`](skills/connect-secrets-manager/SKILL.md). Ticket setup (triage labels, `docs/agents`
guides) is [`set-up-tickets`](skills/set-up-tickets/SKILL.md), reached from step 8 of that skill. The manual list, for reference:

1. Create the three GitHub Apps (`ci-code-reviewer`, `ci-review-responder`, `ci-review-orchestrator`)
   and store their `*_APP_ID` / `*_PRIVATE_KEY` pairs, plus `CLAUDE_CODE_OAUTH_TOKEN`, in your
   Infisical project (see the workflow header for the exact names and folders).
2. Add the repo secrets `INFISICAL_CLIENT_ID` and `INFISICAL_CLIENT_SECRET` (a machine identity) and the
   repo variables `INFISICAL_DOMAIN` and `INFISICAL_PROJECT_SLUG`.
3. Copy [`examples/caller.yml`](examples/caller.yml) to `.github/workflows/claude-code-review.yml`
   and fill in the placeholder. Pin the `uses:` ref **and** `tooling-ref` to the same commit SHA.
   The reviewer is **on by default** once this file is merged, so do steps 1 and 2 first: a run with an
   empty secret or variable fails and names what is missing.
4. Copy the two agent prompts from [`examples/`](examples) to `.agents/agents/` (merge them first: the loop reads them from the base branch) and edit the rules to
   fit the repository. They are templates; the parts marked "CI contract" are read by the workflow.
5. To turn the reviewer off, set the repository variable `CI_CODE_REVIEWER_ENABLED=false`. Unset, or any
   other value, leaves it on. Callers that pin an older commit keep the behaviour of that commit.

Updating every repository is then a one-line bump of the pinned SHA in each caller.

## Inputs

| Input | Meaning |
|---|---|
| `infisical-domain`, `infisical-project-slug` | Where the secrets live (required, yours) |
| `infisical-env-slug` | Default `prod` |
| `infisical-claude-path`, `infisical-github-path` | Folders for the OAuth token and the Apps; default `/claude`, `/github` |
| `runs-on` | JSON runner label for the review, respond and report jobs; default `"ubuntu-latest"` |
| `push-runs-on` | JSON runner label for the push job. Must differ from `runs-on`. Empty disables the responder |
| `base-branch` | Branch PRs must target for the loop to run; default `main`. A PR in a GitHub stack whose stack base is this branch also runs (an upper layer, reviewed against its own base, so its parent's commits are left out). A PR on any other branch with no stack is skipped; a PR the gate cannot classify is reviewed, never skipped. The base is read from the REST API, not from the event payload |
| `protected-paths-extra` | Extra always-protected paths, one bash glob per line, for files inside otherwise editable directories (auth modules, generated files). Adds to the default-deny guard and can never allow a path |
| `tooling-ref` | Commit of this repository to take the guard, scanner and report scripts from |
| `reviewer-agent`, `responder-agent` | Agent prompt paths in the calling repository. They are read from the **base branch**, not from the PR (see design notes). If a file is not on the base yet, the generic template from `tooling-ref` is used, with a warning |
| `allowed-bots` | Comma-separated logins of every other bot that opens or pushes PRs (see the lesson below). Letters, digits and `-` only; `*` is refused. Default empty |
| `orchestrator-bot-login` | Login (no `[bot]`) of the review-orchestrator App; default `ci-review-orchestrator`. A finished `review-verdict` set by it on the PR head lets the review skip itself (see below) |
| `auto-merge-label` | Opt-in label the report job adds when the review approves and removes on any red outcome (including a carried verdict). Empty by default. Pair it with `auto-merge-caller.yml` and require `review-verdict` in branch protection |

## One review per head

A `gate` job (no model, `statuses: read` only) runs before the review and reads the commit statuses of the PR head. When the newest `review-verdict` is `success` or `failure` **and** the orchestrator App set it, the paid review is skipped and the existing verdict stays as it is; the job summary says so, with the SHA. So `ready_for_review`, `reopened` or a base retarget on an unchanged head cost nothing. The review still runs when the status is `pending`, `error`, missing or set by anyone else, when the workflow is re-run (`run_attempt` above 1), and whenever the gate itself fails. A tooling failure (the review or the responder died, or no verdict came out) is reported as `error`, not `failure`: both are red and block a merge that requires `review-verdict`, but only `error` is retried, so `ready_for_review` or `reopened` on the same head runs the review again. `failure` is reserved for a decision about the code (two rounds did not converge, or the responder pushed nothing) and stays until the head changes. The decision is [`scripts/review-skip.sh`](scripts/review-skip.sh).

### Carried verdict: merging the base into an approved PR

A coordinator that merges the base branch into an approved PR creates a new head with no verdict, and
a full review would run again for code nobody wrote. When the head has no finished verdict, the gate
walks first-parent from the head. Every commit since an ancestor that holds an orchestrator-set
`success` must be a **clean base merge**:

- it has exactly 2 parents;
- its second parent is an ancestor of `origin/<base>`;
- `git merge-tree --write-tree <p1> <p2>` produces exactly the commit's tree, so the merge needed no
  conflict resolution and holds no edit.

If all of that holds, the review is skipped and the orchestrator App sets `review-verdict` to
`success` on the new head. The status description and the "Review loop" comment say
`Carried from <sha7>: only clean merges of <base> since`. Only `success` is carried. A `failure`,
`error` or `pending` orchestrator verdict on the way, a verdict set by anyone else, a non-merge
commit, a merge of anything but the base, a tree mismatch, a re-run (`run_attempt` above 1) and any
error in the check all run the normal review. A carried verdict cannot hide new PR code, because
tree equality with the automatic merge is required: the merge adds only what is already on the base.
The decision is [`scripts/review-carry.sh`](scripts/review-carry.sh). The gate fetches the head and
the base branch as commits and trees only (`--filter=blob:none`), not the full clone the review does.

**Upgrading.** Callers get this only after bumping their `uses:` and `tooling-ref` pin. The `gate` job
now asks for `contents: read` besides `statuses: read` (to fetch history), so a caller whose workflow
or job sets narrower `permissions` must allow it. The orchestrator App needs no new permission: the
`report` job already holds its token (`statuses: write`, `pull-requests: write`, `issues: write`).

## Upgrading: the reviewer App needs Issues: read

The reviewer's token now asks for `issues: read`, so the Spec axis can read the issue a PR closes.
`actions/create-github-app-token` **fails when it asks for a permission the installed App does not have**,
so an existing `ci-code-reviewer` App must be granted **Issues: read** (and the installation must accept the
change) before you move a caller to this version. Until then the review job fails at the token step.

## Lesson learned: `allowed-bots`

`claude-code-action` refuses to start on a PR whose actor is a bot unless that bot is listed in
`allowed_bots`. The review loop always allows its own responder and `renovate`, and passes the same list to both the
reviewer and the responder steps (a bot-opened PR triggers both as that bot). **Every other bot that opens or pushes
PRs must be added too**, for example the issue dispatcher's GitHub App: otherwise its PR gets no review,
the run fails before it starts, and `review-verdict` never leaves `pending`. This workflow exposes it as
the `allowed-bots` input (added together with the dispatcher; before that only the responder could be
allowed): `allowed-bots: my-implementer-app` (the app's slug, without `[bot]`). It only adds to the list
and never accepts `*`. The same goes for the App behind `ready-when-green`: it is the actor of the
`ready_for_review` event, so without its slug here the review of every PR it marks ready fails with
`Workflow initiated by non-human actor` (observed live, and observed fixed by adding the slug). A PR
opened before the caller changed can keep running the old caller file until its branch is updated from
the base. **Not yet validated:** the dispatcher run described below stopped at PR-open; a
bot-initiated review of that PR has not been observed.

## Factory pieces

Three more pieces, built and exercised in another repository (author: Jae Wilson) and generalised
here. All share one convention: the caller owns the triggers, secrets are plain GitHub secrets by
default (Infisical is an option), runners come from a `runs-on` JSON input, and the decision scripts are
checked out from this repository at `tooling-ref`, never from the repository being worked on.

| Piece | Status |
|---|---|
| Issue dispatcher | Partly validated live; see below |
| Ready when green | Validated live once: CI went green on a labelled draft, the PR was marked ready, the label came off and the review loop ran. Stacks not observed |
| Label-gated auto-merge | Decision script tested against a stand-in `gh`; **never run live**; concurrency question open |
| Runner selection | Decision script unit-tested; **never run live**; see [`docs/select-runner.md`](docs/select-runner.md) |
| Letta Code | Decision step tested by running it; **never run live** |
| PR title check | Check script run against valid, invalid and hostile titles; **never run live** |
| Release (release-please) | Workflow shape and example configs unit-tested; the `uv.lock` updater run against release-please 17.11.2 on a real lockfile; **never run live** |
| Publish to PyPI | Build checks and the upload command unit-tested; **never run live** (the first upload proves it); see [`docs/publish-pypi.md`](docs/publish-pypi.md) |
| Work status script | Unit-tested against canned `gh` output |
| Claude Code hooks (examples) | Unit-tested; used in interactive sessions before being ported here |

### Issue dispatcher (`dispatch-ready-issues.yml`)

**What it does.** When a ticket changes in a way that can unblock work, it finds every open issue with
the `ready-for-agent` label whose blockers are all closed, claims it (`agent-dispatched`), runs an
implementer agent on it, and opens a PR with `Closes #N`. An issue that ends with no PR gets
`needs-human` and a comment mentioning the owner; removing the label retries it.

**Setup.**

1. Create a GitHub App installed on the repository with: contents write, pull requests write, issues
   read, checks/actions/statuses read. Not `workflows`: GitHub then refuses a push that edits workflow
   files. Store `IMPLEMENTER_APP_ID` and `IMPLEMENTER_APP_PRIVATE_KEY` as repository secrets (only the
   `publish` job reads them), plus `CLAUDE_CODE_OAUTH_TOKEN`.
2. Copy [`examples/dispatch-caller.yml`](examples/dispatch-caller.yml) to
   `.github/workflows/dispatch-ready-issues.yml` and pin `uses:` and `tooling-ref` to one commit SHA.
   Keep its `permissions:` block whole. If a run shows "startup failure" and no jobs, the caller
   grants less than a called job asks for: compare the block with the example at your pinned SHA.
3. Copy [`examples/ticket-implementer.md`](examples/ticket-implementer.md) to
   `.agents/agents/ticket-implementer.md` and edit it. The part marked "CI contract" is read by the workflow.
4. Add the app's slug to `allowed-bots` in your review caller (see the lesson above).
5. Set the repository variable `ISSUE_DISPATCH_ENABLED=true`.

**Inputs** (all optional). `runs-on` (JSON, default `"ubuntu-latest"`), `tooling-ref`, `agent-prompt`
(default `.agents/agents/ticket-implementer.md`), `ready-label`, `claimed-label`, `needs-human-label`,
`ready-for-review-label` (default `ready-for-review`: see below),
`owner-handle` (empty = repository owner) and `mention-owner`, `draft` (default `true`: see below),
`dispatch-limit` (default 2),
`uv-version` and `python-version` (install uv before `setup-command`; empty installs nothing, so set
`uv-version` when your setup or the agent's tools call `uv` and the runner image has none),
`setup-command` (for example `uv sync --frozen`), `extra-allowed-tools`, `extra-protected-paths`,
`mcp-config` and `mcp-allowed-tools` (an MCP server for the agent; **off by default**), and
`secret-source` (`github` by default, or `infisical` with `infisical-domain`, `infisical-project-slug`,
`infisical-env-slug`, `infisical-claude-path`, `infisical-github-path`).

**How the agent commits.** The base tool list admits two git write commands and no other form:
`git add -- <paths>` and `git commit -m '<subject>' -m '<body>'`. The messages go in single quotes,
because a backtick or `$` inside double quotes is refused as a command substitution. The workflow's
prompt says all of this. Do not teach another form in your agent file (`git add -A`, `git add <paths>`
without `--`, a heredoc message): the command is refused, the agent commits nothing, and its finished
work is lost with the runner. The same holds for the review responder.

**Draft PRs.** The agent's PR opens as a **draft** by default (`draft: true`). In a repository whose
automation merges any non-draft PR on green CI, "ready" can mean "merged", so an agent-written PR must
not become ready without a recorded review. A draft is skipped by the review loop until it is marked ready;
`ready-when-green` (below) is the documented path from draft to ready, once its label is on the PR.
Set `draft: false` only if nothing in your repository merges on green CI alone.

**The finished label.** The agent has finished before the PR is opened, so the dispatcher adds
`ready-for-review-label` (default `ready-for-review`) to the draft itself. With `ready-when-green` enabled,
the chain then needs nobody: PR opened, CI green, marked ready, review loop starts. Keep the name equal to
`ready-when-green`'s `ready-label` and to the label named in the `if:` of your `ready-when-green` caller.
The label alone does nothing in a repository that does not run
`ready-when-green`. Set `ready-for-review-label: ""` where automation merges any non-draft PR on green CI
alone and `ready-when-green` is enabled: there a labelled draft would become ready, and so merge, before
any review is recorded. No label is added when `draft` is `false`. If the label cannot be added, the PR
stays open and the job fails with the PR number, so the miss is visible. Add the label by hand then;
do not re-run the job, because a re-run pushes a new branch and opens a second PR.

**Concurrency.** Select-and-claim is serialised inside the workflow (one group per repository), so two
overlapping runs cannot claim the same issue. The example caller's own `concurrency` block uses a different
group name on purpose, and the two label names in the example callers' `if:` are coupled to the
`ready-label` and `needs-human-label` inputs: if you rename a label there, rename it in the caller's `if:` too.

**Security model.** The job boundary is the boundary.

- `select` runs no agent. It picks (`scripts/select_dispatchable.py`) and claims.
- `implement` is the only job with an agent. It holds the job's own read-only `GITHUB_TOKEN` and **no
  GitHub App key**: an agent that can run code can read the secrets of its own job, so the key lives
  only in `publish`. With `secret-source: infisical` it uses a separate machine identity
  (`INFISICAL_AGENT_CLIENT_ID`/`_SECRET`) that can read only the model credential (and `MCP_TOKEN`)
  under `infisical-claude-path`. Its git rules are exact commands (no `git fetch:*`, which admits
  `--upload-pack=CMD`), its edits are confined to the workspace, and `.git/` is denied. It hands over a
  git bundle and the PR text as an artifact.
- `publish` runs no agent and executes nothing the agent wrote. It rebuilds the branch in a fresh
  repository, judges the diff against the default branch as GitHub reports it now with
  `scripts/implementer-protected-paths.sh` (NUL-separated paths, fails closed), refuses a commit message
  that would close an issue (`scripts/reject-closing-keywords.sh`; a squash merge copies commit messages
  into its body), sanitises the PR text (`scripts/sanitize-pr-text.sh`: no stray `Closes`, no live
  `@mentions`), then pushes without force and opens the PR with the only write token. It ignores global
  git config.
- `report` runs no agent and makes sure every claimed issue ends with a PR or a human.
- The agent may not change `.github/`, `.claude/`, agent prompts and skills, `AGENTS.md`/`CLAUDE.md`/
  `CLAUDE.local.md`/`.mcp.json` at any depth, lint config, `scripts/check-*` and `scripts/check_*`, all of `.agents/`, its own prompt, or anything
  in `extra-protected-paths`.
- **Linux runners only.** The tool paths and `base64 -w0` assume GNU tools on Linux.
- **Runners: GitHub-hosted or ephemeral self-hosted only.** On a persistent runner the agent can leave
  files behind (`~/.gitconfig`, a binary earlier on `PATH`) for the next job; a persistent runner is not
  a boundary.
- Accepted risk: the agent runs your repository's code (your tests) with the OAuth token in its
  environment, as the review loop does. Use a token that can write nothing that matters. If you wire an
  MCP server, give it a read-only identity and list read-only tools only.

**Validated vs unverified.** An earlier form of this workflow was run live once, in the repository it
came from: select, claim, implement, publish and opening the PR all worked. **That run used an earlier design** in which the agent
job minted a read-only App token; this version drops the App key from the agent job (it uses the job's
own read-only `GITHUB_TOKEN`, commits as `github-actions[bot]`) and tightens the agent's tool list, a
separate Infisical identity for the agent, commit-message and nested-instruction-file checks. None of
that has run live. **Not validated:** a bot-initiated review of the
resulting PR. The generalised inputs in this repository (defaults, `secret-source: github`, `mcp-config`,
`extra-*`) have only had structural tests (`tests/test_factory_workflows.py`) and no live run, and
`secret-source: infisical` has not been run for this workflow either. Dry-run on a test repository first.

### Ready when green (`ready-when-green.yml`)

**What it does.** An author that has finished adds the `ready-for-review` label to its draft PR (the
issue dispatcher adds it to the PRs it opens; a person or an agent started by hand adds it themselves). Once
the `ci-ok` check is green on its head, the PR is marked ready (which starts the review loop) and the
label is removed. A stacked PR waits while the PR it is based on is still a draft. No label, no flip.

**Setup.** Make a GitHub App (pull requests write, contents write, issues write, checks read, statuses read,
actions read; it can be the same app as another: `ci-review-responder` already has all of these, while
`ci-review-orchestrator` needs Contents write, Checks read and Actions read added) and
store `READY_APP_ID` and `READY_APP_PRIVATE_KEY`. Copy
[`examples/ready-when-green-caller.yml`](examples/ready-when-green-caller.yml), set the CI workflow name
it listens to, pin the SHA, and set `READY_WHEN_GREEN_ENABLED=true`. Your CI must publish a check called
`ci-ok` (or set `ci-check`): one required job that depends on all the others. Then add the App's slug to
`allowed-bots` in your review caller, unless it is the review loop's own responder App: otherwise the
review started by marking the PR ready is refused, because the actor is a bot that is not listed (see the
lesson above). If it is the responder, the review that follows counts as round 2 (the round counter reads who sent the
event), so a first `changes-requested` goes straight to a human. Prefer a separate App and list it.

Contents write is there because GitHub refuses to mark a draft ready for a token without it. The job
checks out only this tooling repository and runs no pull request code. Give the App that permission
**before** you pin a commit that requests it: a token request for a scope the installation lacks is
refused outright, and every run then fails at the mint step.

If this repository also runs the issue dispatcher and merges any non-draft PR on green CI alone, set the
dispatcher's `ready-for-review-label: ""` **before** you enable this workflow. The dispatcher labels every
PR it opens, so here each one would be marked ready, and so merged, before a review is recorded.

**Inputs.** `runs-on`, `tooling-ref`, `ready-label` (default `ready-for-review`), `ci-check`
(default `ci-ok`), `secret-source` and the Infisical coordinates.

**Security model.** `pull_request_target` and `workflow_run` run the caller file from the default branch;
the job checks out only this tooling repository, never PR code, and no event text reaches a shell. The
app token is needed because a PR marked ready with `GITHUB_TOKEN` would start no workflow. Fork PRs are
never touched, and a missing or pending `ci-ok` is never read as green.

**Validated vs unverified.** Unit-tested (`tests/test_ready_when_green.py`), and run live once: CI went
green on a labelled draft, the PR was marked ready, the label came off and the review loop ran. Not yet
observed: a stack cascading (a parent marked ready starting its child), and a run with
`secret-source: infisical`.

### Label-gated auto-merge (`auto-merge.yml`)

**What it does.** Arms GitHub auto-merge on a pull request while it is open, not a draft, targets the
default branch and carries the `automerge` label. It disarms an armed pull request that stops qualifying:
the label removed, the pull request converted to draft, its base changed to another branch, or it joined a
GitHub stack. A pull request in a stack is never armed, even when it targets the default branch: the merge
endpoints cannot merge a stack, and a stack merge would land the open layers below without their reviews.
It merges through the merge-sweep gate or the web UI. Closed and merged pull requests are never touched. GitHub then merges when the
branch's required checks pass. The decision is `scripts/auto_merge.py`, fetched from `tooling-ref` like the
other decision scripts; it reads the pull request's live state, not the event, so every run converges.

**Setup.** First turn on the repository setting **Allow auto-merge** (Settings, General, Pull Requests).
It must be on before a caller is enabled: with it off GitHub refuses the auto-merge request, so the step
fails on each pull request that qualifies.

Two things to know before labelling anything:

- **Labelling can merge at once.** `gh pr merge --auto` merges at once when the pull request is
  already mergeable (clean, or only unstable or hooked). With no required checks on the branch there is
  nothing to wait for, so adding the label merges the pull request right then. Protect the branch with the
  required checks you want first.
- **Warning: a merge made with the workflow token starts no `push` workflows.** GitHub withholds
  workflow runs for events caused by `GITHUB_TOKEN`, so release, deploy or post-merge CI that triggers on
  `push` to the base branch will not run for these merges. Do not rely on them for anything that must run
  after a merge. Set `app-token: true` (and `secret-source: infisical`, or pass `AUTOMERGE_APP_ID` /
  `AUTOMERGE_APP_PRIVATE_KEY`) so the merge request is made by a GitHub App and the resulting push emits
  normal events. The App needs `contents: write` and `pull-requests: write`; the default Infisical names
  are `CI_REVIEW_RESPONDER_APP_ID` and `CI_REVIEW_RESPONDER_PRIVATE_KEY` in `/github`.

Then copy [`examples/auto-merge-caller.yml`](examples/auto-merge-caller.yml) and pin the SHA.

**Review-driven labels.** To let the review loop arm auto-merge, set `auto-merge-label: automerge`
on the review caller (see `examples/caller.yml`). The report job adds the label when the verdict is
success (including a carried verdict) and removes it on any red outcome. The auto-merge caller then
arms or disarms GitHub's native auto-merge. The label is intent only: branch protection must require
`ci-ok` and `review-verdict`, or the label could merge a PR whose review is still pending.

**Auto-merge on approval (no label, no caller file).** When the review approves, the report job also arms GitHub's
native auto-merge on the pull request, for every approved pull request, not only Renovate's. It arms only when the
default branch requires `ci-ok` **and** `review-verdict` pinned to the review App (app id `5731686`). An unpinned
`review-verdict` does not count, because any token could post one. The rules are the ones in `scripts/auto_merge.py`:
no drafts, no pull request into another branch, and no pull request in a GitHub stack. Any red outcome disarms an armed
pull request, whatever the protection says. If the protection cannot be read, or does not meet the policy, nothing is
armed, and the job summary says why. A refused merge or a refused disarm is a notice, never a failed review.
The decision is [`scripts/review_auto_merge.py`](scripts/review_auto_merge.py) (tests in
`tests/test_review_auto_merge.py`). The `Mint the auto-merge token` step asks the review App for `pull-requests` and `contents` write, limited to the
calling repository. It is a separate token, passed only to the two auto-merge calls (the report and carry steps).
Whether GitHub accepts arming on that grant is not yet proven: the first live run on a consumer repository must
show it. If it is refused, the step's notice says so and nothing is armed.

It does not run when the gate skips the review on an unchanged head that already has a verdict (see above). A pull
request approved as a draft is never armed, because the loop does not review drafts. Repositories that also use the
`auto-merge-label` caller keep working: the label is set before the arm call, and the caller arms only what the label
allows.

**Inputs.** `runs-on`, `tooling-ref`, `label` (default `automerge`), `merge-method` (`squash`, `merge` or
`rebase`; default `squash`), `app-token` (default false), `secret-source` (`github` or `infisical`),
the Infisical coordinates, `app-id-secret` and `app-private-key-secret`.

**Security model.** `pull_request_target` runs the caller file from the default branch; the job checks out
only this tooling repository and never the pull request. The job's token has `contents: write` and
`pull-requests: write`, the least `gh pr merge --auto` needs.

**Open question, not answered here.** Whether a job skipped by its `if:` can displace a pending run in a
job-level concurrency group has not been observed on a real pull request. The example caller sidesteps it:
no job-level `if:`, so no run is ever skipped, and every run is idempotent. Observe it on a real pull
request before adding an `if:` to a caller, and record the answer here.

**Validated vs unverified.** The script is tested against a stand-in `gh` (`tests/test_auto_merge_workflow.py`).
**It has never run live.**

### Letta Code (`letta-code.yml`)

**What it does.** Lets someone with write access summon a Letta agent. Three things summon it:

- the trigger phrase (default `@letta-code`) in an issue comment, a pull request comment, a pull
  request review comment or the summary of a pull request review;
- a new issue whose title or body contains the phrase;
- the trigger label (default `letta-code`) added to an **issue**.

A pull request body, a label on a pull request and a push never summon it: the action at the pinned
commit has no trigger for them.

**Off by default.** The caller's job runs only when the repository variable `LETTA_CODE_ENABLED` is
`true`. With it on but no `LETTA_API_KEY` secret or no `agent-id`, the job reports and skips the agent.

**Setup.** Copy [`examples/letta-code-caller.yml`](examples/letta-code-caller.yml), pin the SHA, store
the `LETTA_API_KEY` secret, set the `LETTA_AGENT_ID` variable, then set `LETTA_CODE_ENABLED=true`. The
runner needs bash, npm and the `gh` CLI.

**Inputs.** `runs-on`, `agent-id`, `trigger-phrase`, `label-trigger`.

**Who may summon it.** One step decides, before the action starts. It first checks that the event asks
for the agent (the phrase or the trigger label is present). Only then does it ask GitHub for the
actor's permission on the repository, which must be `write` or `admin`: the same question the action
asks. It refuses:

- anyone with less than write access, including the triage role (which can add labels). The maintain
  role counts as write, so maintainers may summon it;
- any account that is not a user, such as a bot (the action applies the same test), and any login
  GitHub's users endpoint cannot find (some App logins have no `[bot]` suffix);
- any request on a pull request that comes from a fork. A comment there runs in the base repository
  with the secret and the write token, and the action would fetch a branch of the fork's name from the
  base repository: a red run when there is none, work on the wrong branch when there is. A review or
  review comment on a fork's pull request gets no secret from GitHub, so its log says the key is
  missing rather than naming the fork.

Every refusal ends in a few seconds with a green run and no agent. The gate is there because the action
checks write access before it looks for a trigger and **fails** the job for anyone without it, so on a
public repository every outside comment would otherwise be a red run. If the permission lookup itself
fails, the step fails red, so a request is never dropped without a sign.

**Things to know.**

- The job starts on every comment. Each one with no request still costs a runner for a few seconds.
- The gate's phrase test is looser than the action's. The gate accepts the phrase in any letter case
  and anywhere in the text; the action wants the exact case, standing alone. `@Letta-Code`, or the
  phrase inside backticks, passes the gate and the action then does nothing: a green run with no agent.
- An issue opened with both the phrase and the trigger label sends two events, so two agents start.
- An empty `trigger-phrase` switches the phrase triggers off (it would otherwise match every comment).
- The action writes the agent's report to the job summary, which is public on a public repository.
- A commit the agent pushes with `GITHUB_TOKEN` starts no workflow: neither this one nor your CI. So do
  not make this a required check (new heads would never get a run), and push an empty commit or re-run
  CI by hand after the agent has worked on a pull request.
- There is no concurrency group: two requests on one issue run two agents at once. A group would
  cancel a queued request without telling the person who made it.

**Security model.** The agent job holds contents, issues and pull-requests write, and the API key. The
caller must never use `pull_request_target`. A comment on a fork's pull request does run with the
secret and the write token; the deciding step refuses it. No secret and no event text is written into a
shell script or placed in its environment: the deciding step receives true/false answers, the actor's
login and a pull request number, plus the job's own token for read-only API calls. Once summoned,
the agent reads issue, pull request and comment text that anyone may have written, with write access
and the key in hand. The action is pinned by commit SHA, but it installs the latest Letta Code CLI from
npm at run time, so the pin does not fix everything that runs.

**Validated vs unverified.** The deciding step is run for real in
`tests/test_letta_code_workflow.py` against a stand-in for the `gh` CLI, and the rest of the job's
shape is pinned there. What the action does (its triggers, its write-access check, its treatment of
bots, its branch checkout) was read in its source at the pinned commit and never run here. **This
workflow has never run live**: the check name, the behaviour of the expressions on real events, the
API calls with the job's token, and the fork refusal are all unverified.

### PR title check (`pr-title.yml`)

**What it does.** Fails a pull request whose title is not `type(optional scope)!: subject`, so
squash-merge subjects share one style. It prints the format and an example on failure. Optional:
to enforce it, make its check, `title / title` from the example caller, a required status check. It
cannot join `ci-ok`'s `needs`, because `ci-ok` lives in another workflow file and `needs` only names
jobs in the same file. Before requiring it, note that dependency-bot titles (`Bump x from 1 to 2`)
and GitHub's `Revert "..."` titles fail: set the bot's commit prefix (for example `chore(deps):`) and
edit revert titles.

**Setup.** Copy [`examples/pr-title-caller.yml`](examples/pr-title-caller.yml) and pin the SHA. Keep
`edited` in its `types`, so fixing the title reruns the check without a push. Body and base edits
fire it too; each run takes a few seconds of a runner.

**Inputs.** `runs-on`, `types` (allowed types, lowercase letters, separated by spaces, commas or
newlines; default the Conventional Commits set `build chore ci docs feat fix perf refactor revert style
test`). A scope may not contain spaces or parentheses.

**Security model.** No permissions, no checkout and no third-party action. The title reaches the shell
only through `env`, is matched as data and is never printed.

**Validated vs unverified.** The step's script is run for real in `tests/test_pr_title.py`, including a
title with `$(...)`, backticks and a workflow command. **It has never run live**, so the check name
`title / title` is expected, not observed.

### Release (`release.yml`)

**What it does.** Wraps release-please in manifest mode: merging Conventional Commit PRs keeps a
standing release PR (next semver version and changelog) up to date; merging it creates the tag and the
GitHub release and sets outputs (`release-created`, `tag-name`, `version`, `sha`, per-path `releases`).
The caller's publish or deploy job `needs` the release job and runs on those outputs in the same run,
never on a tag-push trigger (tags made with the default token start no workflow). Python uv packages
get `pyproject.toml` and `uv.lock` bumped together; repositories without a package use the `simple` type.

**Setup.** Copy [`examples/release-caller.yml`](examples/release-caller.yml) and the config files from
[`examples/release-please/`](examples/release-please), pin the SHA, and optionally add a
`RELEASE_PLEASE_TOKEN` secret so the release PR runs the required checks. Adoption, token setup,
monorepos, the pre-1.0 rules and migrating a hand-written tag workflow are in
[`docs/release.md`](docs/release.md).

**Inputs.** `runs-on`, `config-file`, `manifest-file`, `target-branch`; optional secret `token`.

**Security model.** `contents`, `pull-requests` and `issues: write` on one job and nothing else, no
checkout, the action pinned by commit SHA, and a refusal to run from a pull request event.

### Publish to PyPI (`python-package.yml` and `actions/publish-pypi`)

**What it does.** Builds a Python package from its release tag, checks it and uploads it to PyPI with
trusted publishing, so no PyPI token is stored. Every repository has the same `publish.yml`; the repository
variable `PYPI_PUBLISH_ENABLED` is the only choice it makes. The upload is a job of the caller's own file that
uses a composite action, because PyPI does not accept a reusable workflow as a trusted publisher.

**Setup.** Copy [`examples/publish-pypi-caller.yml`](examples/publish-pypi-caller.yml) to
`.github/workflows/publish.yml` and pin the SHA. The owner's steps (environment, PyPI publisher, variable)
are in [`docs/publish-pypi.md`](docs/publish-pypi.md).

**Security model.** The build job can read the repository and its checks and cannot upload. The upload job
holds only `id-token: write`, checks out no code, and refuses anything but a tag.

### Work status (`scripts/work_status.py`)

`python3 scripts/work_status.py [ISSUE ...]` prints one line per issue: its PR, whether `ci-ok` and
`review-verdict` are green, and the next action (`mark ready`, `fix CI`, `waits on #N`, `a human merges`,
and so on). Every field is a fact GitHub records; nothing depends on an author ticking a box. Needs
`gh` logged in. Names are overridable with `WORK_QUEUE_LABEL`, `WORK_CI_CHECK`, `WORK_VERDICT_CHECK` and
`WORK_NEEDS_HUMAN_LABEL`. Unit-tested against canned `gh` output only.

### Claude Code hooks (copy-me examples in `examples/hooks/`)

Not reusable workflows: copy the two scripts to `.claude/hooks/` and the entries from
[`settings.example.json`](examples/hooks/settings.example.json) into `.claude/settings.json`.

- `require_issue_link.py` (PreToolUse on Bash) blocks `gh pr create` unless that command names an issue
  (`Closes #N`, `Refs #N`). It reads the command's own text or `--body-file`, ignores text that merely
  mentions a PR create, and fails closed on input it cannot parse.
- `session_start_issues.py` (SessionStart) tells the session which issue it is on, from a
  `feat/<issue>-<slug>` branch name, or lists the `ready-for-agent` queue, in at most ten lines. It is
  silent on any failure.

Both assume the label `ready-for-agent` and that branch convention; edit the constants. Unit-tested.

## Design notes

- **The gate cannot be weakened by the PR it grades.** The protected-path guard, the secret scanner
  and the report script are checked out from this repository at `tooling-ref`, never from the
  pull request.
- **The agents never hold write power.** They get read-mostly tokens, and neither can run
  repository code. The responder's commits travel as a git bundle to a separate job that holds no
  agent, verifies the bundle, runs the guard and the secret scan, and pushes without force.
- **A PR cannot edit its own reviewer.** The reviewer and responder prompts are taken from
  `origin/<base-branch>` ([`scripts/fetch-agent-prompt.sh`](scripts/fetch-agent-prompt.sh)),
  validated (regular file, text, at most 100 KB, starts with a `---` front-matter line) and copied
  to a runner temp folder that the agent follows. A change to `code-reviewer.md` takes effect for
  the PRs after the one that merges it. *First adoption:* when the file does not exist on the base
  yet (the PR that adds the loop), the review falls back to the generic template in
  [`examples/`](examples) from the pinned tooling checkout, with a visible warning and a line in the
  step summary. That template is not controlled by the PR, so this does not let a PR pick its own
  reviewer. Failing closed instead would leave the adoption PR red with nothing to fix, and the
  review is advisory next to the required checks. A file that exists on the base but is invalid is
  an error, never silently replaced. Merge your own prompt files first to get your own rules.
- **The push job verifies, then pushes.** All checks on the agent's bundle live in one script,
  [`scripts/verify-fix-bundle.sh`](scripts/verify-fix-bundle.sh): size cap, bundle integrity, the
  reviewed commit, ancestry, a 20-commit cap, the guard on the net diff and on every commit, and the
  secret scan, all in a fresh repository. It runs before any token is minted; the workflow keeps only
  token minting, the call and the final non-force `git push`. It is tested with real bundles
  (`tests/test_verify_fix_bundle.py`).
- **Default-deny guard.** [`scripts/protected-paths.sh`](scripts/protected-paths.sh) allows only
  source, test and documentation paths; scripts, workflows, Dockerfiles, compose files, configs,
  dependency manifests and agent instructions are always refused.
- **Every commit is judged, not just the net change.** [`scripts/guard-commits.sh`](scripts/guard-commits.sh)
  checks each responder commit against the guard and refuses merge commits, so a protected file
  changed in one commit and put back in the next cannot reach history on a merge or rebase.
- **Merging while the review is pending.** If your repository auto-merges ready PRs, make the review
  gate part of the required check (for example, call this workflow as a job of your main CI workflow
  and add it to the aggregate job's `needs`; a skipped review then counts as a pass, which is also the
  rollback). Keep `edited` in the caller's `types` (see `examples/caller.yml`): a stacked PR that GitHub
  retargets to the base branch fires only `edited`, and without a run on it the green status from the
  skipped run would let it merge unreviewed. A required status that is never posted blocks every PR.
- **One secret per fetch.** Each secret is fetched by name so an agent's environment holds only what
  it needs. The Infisical action is pinned by commit SHA to a version that honours `secret-name`.

## Skill: configure a repository's CI

[`skills/configure-repo-ci/`](skills/configure-repo-ci/SKILL.md) is an agent skill that applies these
conventions to another repository: the `ci-ok` gate, pre-commit as the lint definition, per-role
GitHub Apps and tokens, the review loop, legible run logs, and the known variations and drift seen
across repositories. Copy the folder into your agent's skills directory.

## Develop

```bash
pip install pytest pyyaml
python -m pytest tests -q
bash tests/test-classify-claude-review.sh   # needs jq
```

## Claude Code settings

Shared user settings and a bootstrap script to apply them: [`docs/claude-settings.md`](docs/claude-settings.md).
