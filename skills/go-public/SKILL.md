---
name: go-public
description: Make a private datacrew-space repository public safely. Runs the go-public workflow as a dry run (history and tree secrets, private-terms denylist and commit identity over every commit, required files, workflow safety, branch protection, fork approval, issue text), fixes what it reports, then flips visibility behind an owner approval and verifies it. Use when the owner says "make this repo public", "open-source this", "go public", or before changing a repository's visibility.
---

# Go public

Visibility cannot be taken back: after the flip, anything cloned or forked stays public even if the
repository is made private again. So the flip is the last step, behind a dry run, a typed confirmation
and an environment approval. Steps are AUTO (an agent or script can do it) or OWNER (only a person can).
Read [docs/org/working-rules.md](../../docs/org/working-rules.md) "Public by default" first.

## Rules

- Never weaken a guard or the denylist to make the dry run pass. Fix the repository, or fix the guard
  in its own reviewed pull request.
- An agent never sets a secret, a variable, an environment or a repository setting, and never runs the
  flip. It runs the dry run and reports.
- A denylist line is a POSIX extended regular expression run by `awk`, not PCRE: write `[^a-z0-9]`, never
  `\b`, `\d` or `\w`. An invalid line fails the check (`FAIL issue-text-matcher-error`), it never passes.
- A report names a check, a file path or a denylist entry number, never the matched text. Do not paste
  a match into an issue, a comment or a message.
- If a real secret turns up in history, rotate it first. Deleting it from history is not enough: assume
  it is known.

## Steps

| # | Who | Step | Done when |
|---|---|---|---|
| 1 | OWNER | Create the repository secret `PRIVATE_TERMS` (the denylist; see [docs/guards.md](../../docs/guards.md)). Create the environment `go-public` with required reviewers, and add `GO_PUBLIC_TOKEN` (admin on this repository only) as an environment secret of that environment, never as a repository secret: GitHub then releases it only to the `flip` job, after a reviewer approves. Optionally add the repository secret `GO_PUBLIC_READ_TOKEN`, a read-only token the `check` job uses to read settings, environments and issues (without it the job token is used and the settings checks may only WARN). | The dry run (step 3) prints `PASS environment-reviewers` and does not fail closed on `PRIVATE_TERMS`. No check can see an environment secret, so a missing `GO_PUBLIC_TOKEN` shows up only when the flip job refuses to run: look at the environment page yourself. `scripts/check-ci-setup.sh` does not look at any of these. |
| 2 | AUTO | Add the caller: copy [examples/go-public-caller.yml](../../examples/go-public-caller.yml) to `.github/workflows/go-public.yml`, replacing both `REVIEWED_SHA` placeholders with one reviewed SHA of ci-workflows. Open it as a pull request. A private repository on a billing-blocked account needs a self-hosted runner, so run it with the `runs-on` input set to a self-hosted label (the default is `ubuntu-latest`, which fails to start there). | The PR is merged by someone else. |
| 3 | AUTO | Run the workflow from the Actions tab with `flip` off and `confirm` set to `OWNER/NAME`. | The `check` job is green. |
| 4 | AUTO | Fix every `FAIL` it names, one pull request per theme, and rerun step 3. `WARN branch-protection` or `WARN fork-pr-approval` on a plan that cannot read them becomes an OWNER step 6. | A run with no `FAIL`. |
| 5 | OWNER | Read what the dry run cannot judge: the README, issues and PR text for tone and private context, any binary or image that may hold a name, links to private repositories. | The owner says so in the PR or issue. |
| 6 | OWNER | Set branch protection to require `ci-ok`, and Settings, Actions, "Approval for outside collaborators" to all outside collaborators. Decide where a gated artifact lives (for example the private package index) and pass its URL as `gated-url`. | The next dry run shows `PASS` for both. |
| 7 | OWNER | Run the workflow again with `flip` on, then approve the `go-public` environment. | The `flip` and `verify` jobs are green. |
| 8 | AUTO | Confirm the verify job's two results (anonymous read is 200, the gated URL is 401 or 403) and that secret scanning and push protection are on. Update docs that call the repository private. | Done when the repository's own README and docs make no private claim. |

## What the dry run checks

- Token shapes and private keys in the tree: `gitleaks` and `detect-private-key`, run over every file by
  `pre-commit run --all-files` inside the workflow. (A local pre-commit hook checks only staged
  changes, so it is not a scan of the tree.)
- Token shapes in every commit, one commit at a time so a hit names the commit
  (`scripts/scan-history-secrets.sh`). Pull request refs (`refs/pull/*`) are fetched first, so commits
  that only a closed or fork pull request keeps are scanned too.
- The private-terms denylist and commit identity over every commit
  (`scripts/check-private-terms.sh --all-history`, `scripts/check-commit-identity.sh --all-history`).
- `LICENSE`, `SECURITY.md`, `README.md` exist; no `pull_request_target`; and, in a workflow that an
  outside user can trigger (pull request, issue, comment, `workflow_run`, fork, and similar), every job
  runs on a literal GitHub-hosted label (`ubuntu-*`, `windows-*`, `macos-*`). A custom label, an
  expression, a matrix value or a `uses:` job fails: none proves where it runs
  (`scripts/check_public_readiness.py --tree`).
- The repository is still private; `ci-ok` is a required check; outside-collaborator approval is on
  (`--settings`); the `go-public` environment has required reviewers (`--environment`).
- Issue, pull request and comment text against the denylist, through the same matcher
  (`--issues`).
- A fingerprint of every commit and of the newest issue and comment edit is recorded, and the flip job
  refuses to run if it changed (`--fingerprint`): rerun the dry run after any push or new comment.

Not covered, which is why step 5 exists:

- Commits GitHub keeps reachable only by SHA (a force-pushed-away or deleted branch, a pull request
  head that no ref points at): they cannot be listed or scanned from a clone.
- Text sources the checks do not read: pull request review comments, commit comments, release notes,
  discussions, the wiki, and edit history of issues and comments (an edited-out term stays in the
  history GitHub shows).
- Images and binaries with a name inside, branch and tag names, secrets that match no known shape, and
  anything private that is not in the denylist.

## Related

A repository that moves into the org as a new repository follows the
[privacy checklist](../../docs/org/privacy-checklist.md) instead of this flip.

[docs/guards.md](../../docs/guards.md), [configure-repo-ci](../configure-repo-ci/SKILL.md).
