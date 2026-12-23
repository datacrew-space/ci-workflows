---
name: set-up-ci-flows
description: Take a repository from nothing to working CI agents (code reviewer, responder, orchestrator) and show how to enable the others (issue dispatcher, ready-when-green, @claude mention). Use when the owner asks to "set up the CI agents", "enable the code reviewer", "turn on ci-code-reviewer", "onboard this repo to ci-workflows", "which switch turns this agent on", or asks why no review bot comments on a pull request.
---

# Set up the CI flows

This is the one path. It names each agent, says which switch turns it on, marks every step as AUTO (an
agent or script can do it) or OWNER (only a person can), and ends with a check that proves a real review
happened. [`configure-repo-ci`](../configure-repo-ci/SKILL.md) stays the general CI guide.

This skill is the single list of what a repository adopts from this one: the CI callers, the reviewer
(on by default), and ticket setup (step 8).

## Rules

- **Never enter, print, or ask for a secret value in chat.** Names only. The owner pastes values into the
  secrets manager or into the hidden prompt of `gh secret set` in their own terminal.
- **Ask before changing a repository's settings, secrets or variables**, and before the responder (below).
- **Never merge your own pull request.** The caller and prompts go in through a normal reviewed PR.
- This repository is public: put no private host, name or address in a PR or a log.

## The agents

`ci-code-reviewer` is the reviewer, an agent that posts the review. Claude is the model it runs on; there
is no separate "Claude reviewer". The bot name in a PR is the GitHub App's name.

| Agent | What it does | Posts as | Switch | Needs |
|---|---|---|---|---|
| Reviewer | Reads each ready pull request and posts one review | `ci-code-reviewer[bot]` | On by default once the caller is merged; repository variable `CI_CODE_REVIEWER_ENABLED=false` turns it off | Its App, `CLAUDE_CODE_OAUTH_TOKEN`, the secrets manager connection |
| Responder | After a first "changes requested", answers the review and may **push small fixes** to the PR branch | `ci-review-responder[bot]` (the caller input `responder-bot-login`) | Caller input `push-runs-on` (a runner label that differs from `runs-on`). Unset means off | Its App with Contents write |
| Orchestrator | No model. Sets the `review-verdict` status, posts the loop comment, adds `needs-human` | `ci-review-orchestrator[bot]` | None of its own: it runs with the reviewer | Its App |
| Issue dispatcher | Starts an implementer agent on each ready issue, which opens a PR | The implementer App | Repository variable `ISSUE_DISPATCH_ENABLED=true`; set `dispatch-limit` to 1 first | Implementer App, model token; see [`examples/dispatch-caller.yml`](../../examples/dispatch-caller.yml) |
| Ready when green | Marks a labelled draft PR ready once CI is green, which starts the review | The App behind `READY_APP_ID` | Repository variable `READY_WHEN_GREEN_ENABLED=true` | That App; add its slug to `allowed-bots`; see [`examples/ready-when-green-caller.yml`](../../examples/ready-when-green-caller.yml) |
| `@claude` mention | Answers when someone writes the phrase in an issue or PR | The action's own identity | None: it ends green without acting until its secrets exist | The same two Infisical secrets and variables; see [`examples/claude-mention-caller.yml`](../../examples/claude-mention-caller.yml) |

The steps below set up the first three (the review loop). The last three each have a caller in
`examples/` with the switch in its header; use the same secrets-manager connection.

## Steps

| # | Who | Step | Done when |
|---|-----|------|-----------|
| 1 | OWNER, then AUTO | **Connect the secrets manager** with [`connect-secrets-manager`](../connect-secrets-manager/SKILL.md). The owner creates the machine identity and sets the two secrets; an agent sets the two variables | `gh secret list` shows `INFISICAL_CLIENT_ID` and `INFISICAL_CLIENT_SECRET`; `gh variable list` shows `INFISICAL_DOMAIN` and `INFISICAL_PROJECT_SLUG` |
| 2 | OWNER | **Create and install the three Apps** (reviewer, responder, orchestrator) on the repository with the permissions in [`docs/onboarding.md`](../../docs/onboarding.md#app-permissions). Skip any already installed. App names are unique across GitHub: the responder's name is a caller input | The repository's GitHub Apps settings lists all three |
| 3 | OWNER | **Store the credentials in the secrets manager**: each App's ID and private key, and the Claude token from `claude setup-token`. The names and folders are in [`docs/onboarding.md`](../../docs/onboarding.md#secrets-in-infisical) | The owner confirms the seven names exist in the folders. An agent cannot see them and must not ask for values. Step 7 proves them |
| 4 | AUTO for batch; OWNER at the terminal for the wizard | **Copy the caller and the two agent prompts** into the repository: `bash scripts/onboard-review-loop.sh` (interactive, asks for the secrets) or `--batch` for several repositories ([`docs/onboarding.md`](../../docs/onboarding.md#batch-mode)). Pin to a commit SHA of this repository. Edit the prompts' rules to fit the repository and open a PR | The PR holds `.github/workflows/claude-code-review.yml` and `.agents/agents/*.md`, with the `uses:` ref and `tooling-ref` the same 40-hex SHA |
| 5 | OWNER | **Merge that PR** the normal reviewed way, only after steps 1 to 3: merging the caller switches the reviewer on, and a run with an empty secret or variable fails. The workflow reads the prompts from the base branch, so they must merge first | `scripts/check-ci-setup.sh OWNER/NAME` finds the caller by its `uses: ...claude-code-review.yml@REF` line (any file name) and shows it, matching refs and the pin as PASS |
| 6 | AUTO | **Check the switch.** The reviewer needs no variable. If `CI_CODE_REVIEWER_ENABLED` is `false` and the owner wants it on, delete it (`gh variable delete CI_CODE_REVIEWER_ENABLED --repo OWNER/NAME`). If the old `CLAUDE_REVIEW_ENABLED` is set, delete it too | The check shows `CI_CODE_REVIEWER_ENABLED` as PASS (unset or `true`) and no leftover warning |
| 7 | AUTO | **Prove it with one real PR.** Open a small non-draft PR (or mark a draft ready) and wait for the workflow | `ci-code-reviewer[bot]` posted a review on it, and the check's "latest review" line is PASS. A run that was skipped or failed is not proof |
| 8 | AUTO, after the owner agrees | **Set up tickets** with [`set-up-tickets`](../set-up-tickets/SKILL.md): the triage labels (the dispatcher needs `ready-for-agent`), the `docs/agents` guides and the AGENTS.md block | That skill's steps 3 and 4 are done: five labels listed, guides added or kept |
| 9 | AUTO, then OWNER | **Turn Renovate on**, so later versions of these workflows arrive as pull requests. Add the `renovate.json` from [`docs/renovate.md`](../../docs/renovate.md#use-it) in a PR. The owner checks that the Renovate App covers the repository. If an open "Configure Renovate" pull request exists, merge your PR first: closing that one by hand before a config is on the default branch switches Renovate off | `renovate.json` on the default branch extends the ci-workflows preset, and Renovate has opened a pull request or a dependency dashboard issue |

Run the check any time; before step 7 the review line is MISSING by design:

```bash
bash scripts/check-ci-setup.sh OWNER/NAME
```

It is read-only, prints PASS, MISSING or UNKNOWN (a failed API call is UNKNOWN, never a pass), and exits
non-zero while a required item is MISSING or UNKNOWN. If you named the reviewer App differently, set
`CI_REVIEWER_LOGIN='your-app[bot]'`.

## The responder is a separate, explicit choice

The responder can push commits to a PR branch. Do not turn it on as part of the steps above. After step 7,
ask the owner: "Should a responder agent push small fixes to PR branches in this repository?" Only on a
yes, set the caller's `push-runs-on` input (a PR to the caller), on a runner label that differs from
`runs-on`; see the comments in [`examples/caller.yml`](../../examples/caller.yml) and the isolation note in
the workflow header. The check reports it as ON or OFF.

## When the repository moves to a new owner

Transferring or renaming a repository that already has these flows keeps the callers working but can
leave stale paths. After the move, an agent checks each item; the owner does the OWNER ones.

1. **OWNER:** run the exposure scan first (secrets, personal data, private names across the whole
   history). A real hit means rotate and clean up before the repository is widened.
2. **OWNER:** transfer and rename in one call, as the repository's admin:
   `gh api -X POST repos/OLD_OWNER/OLD_NAME/transfer -f new_owner=NEW_OWNER -f new_name=NEW_NAME`.
   Wait until `repos/NEW_OWNER/NEW_NAME` resolves. Never create a new repository under the old name:
   that breaks the redirect.
3. **AUTO:** confirm the repository variables from step 1 and the runner variable are still set. They
   came across in the one transfer checked, so verify rather than assume.
4. **OWNER:** confirm the secrets from step 1, the three Apps (installed on the new location) and branch
   protection (the required check keeps its name and app) still hold. Whether secrets survive a transfer
   is unverified here.
5. **AUTO:** self-hosted runners are bound to a repository. Confirm each is online under the new path,
   and update whatever inventory or script registers them, because it still names the old path and works
   only through the redirect until updated.
6. **AUTO:** update every reference to the old `OLD_OWNER/OLD_NAME`: clone URLs, docs, comments, package
   metadata, and `.agents/upstream.yaml` in the moved repository and in every repository that lists it as
   an upstream.
7. **AUTO:** prove it with one real PR (step 7 above). A skipped or seconds-long run means a runner or
   variable is wrong.

## If a step fails

- No review bot comments: run the check and read the first MISSING or UNKNOWN line. Then read the run
  page of the workflow; each job writes its decision to the step summary.
- Wrong bot name, bot refused as a non-human actor, a skipped review: see
  [`docs/onboarding.md`](../../docs/onboarding.md) and the "Rules that cost us" in
  [`configure-repo-ci`](../configure-repo-ci/SKILL.md).
- Roll back by setting `CI_CODE_REVIEWER_ENABLED=false`; the Apps and secrets can stay.
