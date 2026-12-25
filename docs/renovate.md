# Renovate preset: bump ci-workflows pins together

A repository that uses this one pins it in up to four places, all to the same commit SHA:

| Where | Looks like |
|---|---|
| a reusable workflow call | `uses: datacrew-space/ci-workflows/.github/workflows/python-ci.yml@<sha>` |
| an action | `uses: datacrew-space/ci-workflows/actions/publish-pypi@<sha>` |
| the matching input | `tooling-ref: <sha>` |
| the pre-commit hooks | `repo: https://github.com/datacrew-space/ci-workflows` then `rev: <sha>` |

`configs/renovate-ci-workflows.json` is a Renovate preset that finds all of them and moves them to the same
commit in one pull request. The pins stay full commit SHAs.

## Use it

In the consumer's `renovate.json`:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": [
    "config:recommended",
    "github>datacrew-space/ci-workflows//configs/renovate-ci-workflows"
  ]
}
```

Renovate must be installed on the consumer repository (that is a repository or organisation setting, not
part of this preset). In a private repository the runner selector already trusts Renovate; see
[select-runner.md](select-runner.md). The preset reads `.github/workflows/*.yml` and `.pre-commit-config.yaml`.

## What it does

- One custom regex manager owns these pins, with datasource `git-refs` and the value `main`: this
  repository has no tags, so "latest" means the head of `main`. Renovate proposes a new commit SHA and
  rewrites the SHA in each place.
- The built-in `github-actions` and `pre-commit` managers are disabled for this one package, so they do
  not open competing pull requests.
- All of them land in one pull request on the branch `renovate/ci-workflows-pins`. It is never
  automerged.
- It does not touch other hooks. The `pre-commit` manager is off by default in Renovate, so `rev:` bumps
  for ruff, actionlint and the other hook repositories need `"pre-commit": { "enabled": true }` in the
  consumer's config. That is a choice for each repository.
- Not covered: callers that pin `@main` on purpose (the guards caller in this repository's own CI), and
  `uses:` refs in other organisations.

## `ruff-base.toml` still needs a human

`configs/ruff-base.toml` is copied into each consumer, because ruff cannot extend a URL, and Renovate
cannot update that copy.

`python-ci.yml` already guards it. Its lint job has a step, "Check ruff-base.toml against the pinned upstream
copy", that fetches `configs/ruff-base.toml` at `tooling-ref` and runs `diff` against the repository's copy.
When they differ the step fails with an error that says to copy the pinned file over it. So:

- If `configs/ruff-base.toml` did not change between the old and new commit, the grouped pull request is
  green and needs nothing more.
- If it changed, the pull request's lint job fails on that step. Copy `configs/ruff-base.toml` at the new
  commit over the repository's `ruff-base.toml`, fix any new findings (put repository-specific rules in
  `ruff.toml`), and push to the Renovate branch.

There is no automation for the copy. The failing check is the signal, and the pull request is not merged
until the copy matches.

## Python image limit (3.13)

The preset limits the official `python` Docker image to the 3.13 line: `allowedVersions` is
`/^3\.13(\.\d+)?(-[A-Za-z0-9.-]+)?$/`, on the `docker` datasource, for the names `python` and
`docker.io/library/python`. Renovate's `config:recommended` has no ceiling, so consumer repositories were
offered 3.14 and 3.15 image bumps.

Why the limit exists: the repository standard is Python 3.13, and `python-ci.yml` defaults to `3.13`. A
bump to 3.14 would move the images without moving the workflow's default, so the two would disagree. The
rule keeps every 3.13 patch and flavour tag (`3.13`, `3.13-slim-trixie`, `3.13.18-slim-bookworm`) and
digest updates, and blocks the later minors in every tag form.

What lifts it: a decision by Jae to raise the Python standard. The lift is one change, in the same pull
request: move the `python-ci.yml` default, the `allowedVersions` in `configs/renovate-ci-workflows.json`,
and the 3.13 expectations in `tests/test_renovate_preset.py`. Do not remove the rule alone: the default and
the images would then disagree again.

The rule covers only the image. Other Python version fields are not covered here.

## Tests

`tests/test_renovate_preset.py` runs the preset's patterns over a sample workflow and pre-commit file and
checks that near misses (other organisations, tags, branches, short SHAs, another repository's `rev`) do not
match. `tests/test_renovate_config.py` covers this repository's own `renovate.json`.

To check the preset against real Renovate, run `renovate-config-validator --strict configs/renovate-ci-workflows.json`.
For a dry run on a checkout, use `renovate --platform=local --dry-run=full` from the consumer's directory
and look for the single `renovate/ci-workflows-pins` branch.
