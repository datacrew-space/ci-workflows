# ci-workflows

Reusable GitHub Actions workflows: a Claude code-review loop (reviewer agent, optional responder
agent, status report). `README.md` explains usage; the header of
`.github/workflows/claude-code-review.yml` explains the flow.

## Upstream

This repo is the root of the chain `homestead -> crew-blog -> app-baseline -> ci-workflows`: it has nothing upstream. Every other repo checks here before it writes its own CI workflow, review step or lint config, and reads `GLOSSARY.md` for the terms (Claude code-review loop, `ci-ok`) it must use as written. The chain is declared in each repo's `.agents/upstream.yaml`.

If a downstream repo needs a CI primitive that every downstream will want, it belongs here, not copied into the downstream repo.

Before you write new code, run `python3 -I scripts/find_upstream.py <query>` and reuse a hit (see `skills/find-upstream/SKILL.md`). Children get the same pointer from the `set-up-tickets` AGENTS.md block.

## Layout

- `.github/workflows/` the reusable workflow and this repo's own CI.
- `actions/` composite actions, for steps that must run in a job of the caller's own file.
- `scripts/` guard, scanner and report scripts. Callers pin and run these at a commit SHA.
- `tests/` pytest and shell tests for the scripts and the workflow structure.
- `examples/` caller workflow and CI agent prompt templates. `agents/` on-demand reviewer agent.
- `skills/` agent skills. `skills/set-up-ci-flows/` is the one path to enable the CI agents in a
  repository (start there; it names each agent and its switch). `skills/connect-secrets-manager/`
  connects the secrets manager it needs. `skills/find-upstream/` searches the primitives index before you build
  (`scripts/find_upstream.py`). `skills/configure-repo-ci/` sets up or audits a repository's
  CI, CD and branch configuration with this repository's conventions. `skills/set-up-tickets/` adds the
  triage labels, the `docs/agents` guides and the AGENTS.md block to a repository
  (`scripts/ensure-triage-labels.sh`, `scripts/add-ticket-docs.sh`). `skills/go-public/` makes a private repository public behind a dry run, a typed confirmation and an
  environment approval (`.github/workflows/go-public.yml`, `scripts/check_public_readiness.py`).
- `scripts/check-ci-setup.sh OWNER/NAME` is a read-only check of a repository's review-loop setup.

## Commands

```bash
python -m pytest tests -q                    # needs pytest and pyyaml
bash tests/test-classify-claude-review.sh    # needs jq
pre-commit install --hook-type pre-commit --hook-type commit-msg   # local guards, see docs/guards.md
```

CI (`.github/workflows/ci.yml`) runs the tests, actionlint and both public-repo guards. With no
denylist on your machine, the private-terms hook skips with a warning; in CI it fails closed.

## Rules

Org-wide rules: [`docs/org/working-rules.md`](docs/org/working-rules.md). Vocabulary:
[`GLOSSARY.md`](GLOSSARY.md). Org context and the repository map: [`docs/org/README.md`](docs/org/README.md).

Specific to this repository:

- It is public, and so are its PR text and CI logs. Write nothing private (see *Public by default*
  in `docs/org/working-rules.md`); use placeholders. Never echo a secret or an untrusted PR field
  into a log.
- Commit with a GitHub noreply address. Repository git config is not versioned, so set it on each
  fresh clone: `git config user.email <id>+<login>@users.noreply.github.com`. The `commit-identity`
  hook refuses anything else.
- The guard, scanner and report scripts live in `scripts/`, and callers run them pinned to a commit
  SHA (`tooling-ref`). This repository's own CI runs them from `main` by design; see
  [`docs/guards.md`](docs/guards.md). Never weaken one to make a change pass. Rules, hooks and the CI gate are in
  [`docs/guards.md`](docs/guards.md).
- Never force-push, never push to `main`, never merge your own PR.
- Where workflows run: trusted work in private repositories runs on the adopter's own runners, CD and
  release included, and everything else is GitHub-hosted by design. A hosted job that never starts is
  often intended: check [ADR 0002](docs/adr/0002-workflows-run-on-your-own-runners-for-trusted-accounts.md)
  before moving it onto a self-hosted label.

## Agent skills

### Issue tracker

GitHub Issues on `datacrew-space/ci-workflows`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`,
`wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root, and `docs/adr/`. See
`docs/agents/domain.md`.
