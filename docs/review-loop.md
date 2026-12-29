# The review loop: set up and details

Moved from the README. The README has the short version.

## Use it from a repository

**Start with the [`set-up-ci-flows`](../skills/set-up-ci-flows/SKILL.md) skill.** It is the one path: it names
each agent and the switch that turns it on, marks which steps an agent or script can do and which only
the owner can, and ends with a check that a real review happened
(`scripts/check-ci-setup.sh OWNER/NAME`). Connecting the secrets manager is its own skill,
[`connect-secrets-manager`](../skills/connect-secrets-manager/SKILL.md). Ticket setup (triage labels, `docs/agents`
guides) is [`set-up-tickets`](../skills/set-up-tickets/SKILL.md), reached from step 8 of that skill. The manual list, for reference:

1. Create the three GitHub Apps (`ci-code-reviewer`, `ci-review-responder`, `ci-review-orchestrator`)
   and store their `*_APP_ID` / `*_PRIVATE_KEY` pairs, plus `CLAUDE_CODE_OAUTH_TOKEN`, in your
   Infisical project (see the workflow header for the exact names and folders).
2. Add the repo secrets `INFISICAL_CLIENT_ID` and `INFISICAL_CLIENT_SECRET` (a machine identity) and the
   repo variables `INFISICAL_DOMAIN` and `INFISICAL_PROJECT_SLUG`.
3. Copy [`examples/caller.yml`](../examples/caller.yml) to `.github/workflows/claude-code-review.yml`
   and fill in the placeholder. Pin the `uses:` ref **and** `tooling-ref` to the same commit SHA.
   The reviewer is **on by default** once this file is merged, so do steps 1 and 2 first: a run with an
   empty secret or variable fails and names what is missing.
4. Copy the two agent prompts from [`examples/`](../examples) to `.agents/agents/` (merge them first: the loop reads them from the base branch) and edit the rules to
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
| `base-branch` | Branch PRs must target for the loop to run; default `main`. A PR on any other base (a stacked PR) is skipped, because the reviewer's diff would include its parent's commits |
| `protected-paths-extra` | Extra always-protected paths, one bash glob per line, for files inside otherwise editable directories (auth modules, generated files). Adds to the default-deny guard and can never allow a path |
| `tooling-ref` | Commit of this repository to take the guard, scanner and report scripts from |
| `reviewer-agent`, `responder-agent` | Agent prompt paths in the calling repository. They are read from the **base branch**, not from the PR (see design notes). If a file is not on the base yet, the generic template from `tooling-ref` is used, with a warning |
| `allowed-bots` | Comma-separated logins of every other bot that opens or pushes PRs (see the lesson below). Letters, digits and `-` only; `*` is refused. Default empty |
| `orchestrator-bot-login` | Login (no `[bot]`) of the review-orchestrator App; default `ci-review-orchestrator`. A finished `review-verdict` set by it on the PR head lets the review skip itself (see below) |
| `auto-merge-label` | Opt-in label the report job adds when the review approves and removes on any red outcome (including a carried verdict). Empty by default. Pair it with `auto-merge-caller.yml` and require `review-verdict` in branch protection |

## One review per head

A `gate` job (no model, `statuses: read` only) runs before the review and reads the commit statuses of the PR head. When the newest `review-verdict` is `success` or `failure` **and** the orchestrator App set it, the paid review is skipped and the existing verdict stays as it is; the job summary says so, with the SHA. So `ready_for_review`, `reopened` or a base retarget on an unchanged head cost nothing. The review still runs when the status is `pending`, `error`, missing or set by anyone else, when the workflow is re-run (`run_attempt` above 1), and whenever the gate itself fails. A tooling failure (the review or the responder died, or no verdict came out) is reported as `error`, not `failure`: both are red and block a merge that requires `review-verdict`, but only `error` is retried, so `ready_for_review` or `reopened` on the same head runs the review again. `failure` is reserved for a decision about the code (two rounds did not converge, or the responder pushed nothing) and stays until the head changes. The decision is [`scripts/review-skip.sh`](../scripts/review-skip.sh).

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
The decision is [`scripts/review-carry.sh`](../scripts/review-carry.sh). The gate fetches the head and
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
`allowed_bots`. The review loop always allows its own responder, and passes the same list to both the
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
