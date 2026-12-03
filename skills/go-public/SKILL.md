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
- A report names a check, a file path or a denylist entry number, never the matched text. Do not paste
  a match into an issue, a comment or a message.
- If a real secret turns up in history, rotate it first. Deleting it from history is not enough: assume
  it is known.

## Steps

| # | Who | Step | Done when |
|---|---|---|---|
| 1 | OWNER | Create the repository secrets `PRIVATE_TERMS` (the denylist; see [docs/guards.md](../../docs/guards.md)) and `GO_PUBLIC_TOKEN` (admin on this repository only), and the environment `go-public` with required reviewers. | `scripts/check-ci-setup.sh OWNER/NAME` shows no missing secret, and the environment lists a reviewer. |
| 2 | AUTO | Add the caller: copy [examples/go-public-caller.yml](../../examples/go-public-caller.yml) to `.github/workflows/go-public.yml`, pinning `uses:` and `tooling-ref` to one reviewed SHA. Open it as a pull request. | The PR is merged by someone else. |
| 3 | AUTO | Run the workflow from the Actions tab with `flip` off and `confirm` set to `OWNER/NAME`. | The `check` job is green. |
| 4 | AUTO | Fix every `FAIL` it names, one pull request per theme, and rerun step 3. `WARN branch-protection` or `WARN fork-pr-approval` on a plan that cannot read them becomes an OWNER step 6. | A run with no `FAIL`. |
| 5 | OWNER | Read what the dry run cannot judge: the README, issues and PR text for tone and private context, any binary or image that may hold a name, links to private repositories. | The owner says so in the PR or issue. |
| 6 | OWNER | Set branch protection to require `ci-ok`, and Settings, Actions, "Approval for outside collaborators" to all outside collaborators. Decide where a gated artifact lives (for example the private package index) and pass its URL as `gated-url`. | The next dry run shows `PASS` for both. |
| 7 | OWNER | Run the workflow again with `flip` on, then approve the `go-public` environment. | The `flip` and `verify` jobs are green. |
| 8 | AUTO | Confirm the verify job's two results (anonymous read is 200, the gated URL is 401 or 403) and that secret scanning and push protection are on. Update docs that call the repository private. | Done when the repository's own README and docs make no private claim. |

## What the dry run checks

- Token shapes and private keys in the tree (`gitleaks`, `detect-private-key`) and in every commit
  (`scripts/scan-secrets.sh`).
- The private-terms denylist and commit identity over every commit
  (`scripts/check-private-terms.sh --all-history`, `scripts/check-commit-identity.sh --all-history`).
- `LICENSE`, `SECURITY.md`, `README.md` exist; no `pull_request_target`; no self-hosted runner reachable
  from a pull request (`scripts/check_public_readiness.py --tree`).
- The repository is still private; `ci-ok` is a required check; outside-collaborator approval is on
  (`--settings`).
- Issue, pull request and comment text against the denylist (`--issues`).

Not covered: images and binaries with a name inside, branch and tag names, secrets that match no known
shape, and anything private that is not in the denylist. That is why step 5 exists.

## Related

[docs/guards.md](../../docs/guards.md), [configure-repo-ci](../configure-repo-ci/SKILL.md).
