# Releases with release-please

A reusable workflow that wraps [release-please](https://github.com/googleapis/release-please) in
manifest mode, so every repository releases the same way: Conventional Commits on `main` decide the
next semver version, a standing **release PR** carries the version bump and changelog, and merging it
creates the tag and the GitHub release. The repository's own build, publish or deploy job then runs
**in the same workflow run**, gated on the release.

| Piece | Path |
|---|---|
| Reusable workflow | `.github/workflows/release.yml` |
| Caller (single package, with a gated publish job) | `examples/release-caller.yml` |
| Caller (monorepo, one gated job per package) | `examples/release-monorepo-caller.yml` |
| Config and manifest: Python uv package | `examples/release-please/python-uv/` |
| Config and manifest: no package (`simple`) | `examples/release-please/simple/` |
| Config and manifest: monorepo | `examples/release-please/monorepo/` |

## How a release happens

1. A PR with a Conventional Commit title is squash-merged to `main` (see [`pr-title.yml`](../README.md#pr-title-check-pr-titleyml)).
2. The release workflow runs on that push. release-please reads the commits since the last release and
   opens or updates the release PR with the changelog and the version
   files changed.
3. Merging the release PR is the release decision. The same workflow, on that push, creates the tag
   and the GitHub release and sets its outputs. If the repository curates its changelog (see
   [Writing the changelog](#writing-the-changelog)), this is also the last moment to do it.
4. Jobs that `need` the release job and check `release-created` run next: build, contract check,
   publish, deploy.

The version comes only from the commit types on `main`: `fix` bumps patch, `feat` bumps minor, and `!`
or a `BREAKING CHANGE:` footer bumps major (see [Before 1.0](#before-10)). `chore`, `docs`, `ci`,
`test`, `style` and `refactor` commits alone open no release PR, so the gated job does not run.

## Adopt it

1. **Config.** Copy the two files from the example that fits into the repository root:
   [`python-uv/`](../examples/release-please/python-uv) (a uv project: `pyproject.toml` and the
   project's own entry in `uv.lock`), [`simple/`](../examples/release-please/simple) (no package: infra,
   docs; keeps the version in `version.txt`), or a [monorepo](#monorepo). For a Node package set
   `"release-type": "node"` (it bumps `package.json` and `package-lock.json`). release-please also supports
   many other types; see its [documentation](https://github.com/googleapis/release-please#strategy-language-types-supported).
2. **Seed the manifest** with the version that is released today (see [Seed the version](#seed-the-version)).
3. **Runner variable.** Set the repository variable `CI_RUNS_ON` to a JSON label list such as
   `["self-hosted","linux"]`. Nothing falls back to a GitHub-hosted runner.
4. **Caller.** Copy [`examples/release-caller.yml`](../examples/release-caller.yml) to
   `.github/workflows/release.yml` and pin `uses:` to one reviewed commit SHA of this repository.
   Replace the placeholder `publish` job with your own, keeping `needs: release` and the `if:`.
5. **Settings.** Under Settings, Actions, General, allow GitHub Actions to create and approve pull
   requests (needed when the release PR is opened with the default token). Set up the
   [token](#the-release-pr-and-required-checks) so the release PR runs the required checks.
6. The release PR's title is `chore(main): release <version>` for a single package and
   `chore: release main` for a monorepo's grouped PR; both pass the Conventional Commits
   [PR-title check](../README.md#pr-title-check-pr-titleyml) (checked against `pr-title.yml`'s script).
   With `separate-pull-requests` each title carries the package, for example `chore(main): release my-api 1.2.3`.

### The workflow's interface

| Input | Default | Meaning |
|---|---|---|
| `runs-on` | **required** | **JSON** label or label array, e.g. `'["self-hosted","linux"]'`. Pass `${{ vars.CI_RUNS_ON }}`; there is no GitHub-hosted fallback, so an unset variable fails the run visibly |
| `config-file` | `release-please-config.json` | Path of the config in the caller's repository |
| `manifest-file` | `.release-please-manifest.json` | Path of the manifest |
| `target-branch` | empty | Branch for the release PR. Empty detects the default branch |

| Secret | Meaning |
|---|---|
| `token` | Optional. A token used instead of `GITHUB_TOKEN` (see below) |

| Output | Meaning |
|---|---|
| `release-created` | `'true'` or `'false'`: the root package (`.`) was released in this run |
| `tag-name`, `version`, `sha`, `html-url` | The root package's tag (`v1.2.3`), version (`1.2.3`), tagged commit and release URL. Empty when not released |
| `releases-created` | `'true'` or `'false'`: any package was released |
| `paths-released` | JSON array of the released package paths (`[]` when none, `["."]` for the root package) |
| `releases` | JSON object of every action output, keyed `<path>--tag_name`, `<path>--version`, `<path>--sha`, `<path>--release_created`, `<path>--body` and so on. For monorepos |
| `prs-created` | `'true'` or `'false'`: a release PR was created or updated |

Outputs are strings: compare with `== 'true'`.

The job holds `contents: write`, `pull-requests: write` and `issues: write` (the tag and release, the
release PR, its labels) and nothing else. A called workflow cannot hold more than its caller grants, so
the caller's `release` job grants the same three. The workflow does no checkout and runs no repository
code; the third-party action is pinned by commit SHA. It runs only from `push`, `workflow_dispatch` and
`schedule` and refuses every other event (`pull_request`, `pull_request_target`, `workflow_run`,
`issue_comment`, ...), so the token never reaches code a stranger can influence. The action runs on
node24, so a self-hosted runner needs a runner release that supports node24 actions.

## Gate publish and deploy on the outputs

Never let a publish or deploy depend only on `push: tags` or `release: published`. A tag or release created
with the default `GITHUB_TOKEN` does not start any other workflow (GitHub's rule against recursive
runs), so such a workflow stays silent. Make the job part of the release workflow run:

```yaml
  publish:
    needs: release
    if: needs.release.outputs.release-created == 'true'
    steps:
      - uses: actions/checkout@<sha>
        with:
          ref: ${{ needs.release.outputs.sha }}   # the tagged commit, not whatever main is by now
```

Never put `releases`, `tag-name` or any release note into a `run:` script with `${{ }}`: the notes are
commit text, so that is shell injection. Pass them through `env:` and read the variable, as the example
callers do.

Check out `outputs.sha`: `main` may have moved on by the time the job starts. When a job is skipped
because nothing was released, a `ci-ok`-style gate that `needs` it must treat `skipped` as a pass.

**Retrying.** If the release job succeeded and only `publish` failed, open the original run and choose
"Re-run failed jobs": the release job's outputs are kept. A new run (or `workflow_dispatch`) finds
nothing left to release, so `release-created` is `'false'` and `publish` is skipped. The caller
serialises runs per branch and never cancels one in progress; GitHub keeps only one queued run, so an
older queued run can be replaced by a newer one, which is safe because release-please reads the
repository's state, not the event.

**PyPI is the exception.** PyPI ties the upload to one workflow file, so the shared PyPI layer lives in its
own `publish.yml`, which starts from `release: published` or by hand on the tag. With a
`RELEASE_PLEASE_TOKEN` the release starts it. Without one it stays silent, and somebody starts it by hand:
`gh workflow run publish.yml --ref vX.Y.Z`. See [publish-pypi.md](publish-pypi.md). Do not also publish to
PyPI from a job here.

If you give the release a `token`, the tag push also starts any `on: push: tags` workflow. Keep only
one publish path: delete the old tag-triggered workflow when you migrate, or the wheel is published twice.

## The release PR and required checks

A pull request opened with `GITHUB_TOKEN` starts no workflows, so the repository's required checks
(`ci-ok`) never report on it and it cannot merge under branch protection. Give release-please a token
that is not `GITHUB_TOKEN`:

1. Create a fine-grained personal access token (or a machine user's) restricted to the repository with
   **Contents**, **Pull requests** and **Issues**: read and write. Its owner must be allowed to push
   branches to the repository.
2. Store it as the repository secret `RELEASE_PLEASE_TOKEN` (the example caller passes it as `token`).
3. Rotate it before it expires. An expired token fails the release job on its first API call.

A GitHub App installation token works the same way, but a token minted in one job cannot be passed to
the called workflow through a job output (GitHub drops secret-looking outputs), so use a PAT here, or
open an issue to add App credentials as inputs.

The secret is optional on purpose. Without it the action falls back to `GITHUB_TOKEN`, and:

- the release PR is opened, but no `pull_request` workflow runs on it. A person can close and reopen
  the PR (or push an empty commit to its branch) to start the checks; an event caused by a person does
  start workflows. Never merge past red or missing required checks with `--admin`.
- the tag and release still work, and so do the gated jobs, because they are part of the same run.

The workflow accepts only `push`, `workflow_dispatch` and `schedule` runs, so the token is not exposed
to fork pull requests (a fork's `pull_request` run gets no repository secrets, and the workflow also
refuses that event and every other one).

## Writing the changelog

release-please's changelog is mechanical: it groups commit subjects under headings like "Features" and
"Bug Fixes," and it never renders commit body prose into it (only a `BREAKING CHANGE` footer gets
special handling). It has no notion of a spec or a user story, so left alone the changelog is
code-centric ("what we did"), not outcome-centric ("what you can now do"). A repository may layer the
following convention on top of `release.yml` by discipline alone, in how commits are written and how
the release PR is curated; it changes nothing about the workflow or about release-please's own
mechanics.

1. **Cite the user story in the commit body.** If the work was planned against a spec's numbered story
   list, carry that citation into the commit that lands on `main`, as a trailing line:

   ```
   fix: skip polling a Feed once it is paused

   Story 6 (my-api#121): a paused Feed is not polled.
   ```

   release-please does not surface this line by itself; it exists so that whoever curates the release
   PR (next) can find which commits satisfy which story. Put it in the commit body, not only the PR
   description — on squash merge, GitHub keeps the commit body only when the repository's squash
   default is "Pull request title and description." With "Pull request title only," the citation never
   reaches `main`.
2. **Curate the release PR body right before merging it, and not before.** This is the one deliberate
   checkpoint staged release already gives you. The GitHub Release's notes are taken from the merged
   release PR body, so editing that body is what changes what gets published. Lead with one line per
   cited story, in outcome language pulled from the spec ("You can now register a Feed through the API
   without a PR"); list a commit that cites no story under a plain "Also" heading; then demote
   release-please's own Features/Bug Fixes list to a "Changes" section underneath, for anyone who wants
   the code-level detail. Curate last: release-please rewrites the release PR's branch and body whenever
   a later commit on `main` changes the notes, which overwrites any earlier curation.
3. **Never invent a story a commit doesn't cite.** An uncited commit stays under "Also"; it does not get
   forced into an invented outcome line.

For example, release-please might generate:

```
### Features
* add Feed pause endpoint (#120)
### Bug Fixes
* skip polling a paused Feed (#121)
```

Curated before merge, with only `#121`'s commit carrying a story citation:

```
Story 6: a paused Feed is not polled.

## Also
* add Feed pause endpoint (#120)

## Changes
### Features
* add Feed pause endpoint (#120)
### Bug Fixes
* skip polling a paused Feed (#121)
```

## Python with uv

`python-uv/release-please-config.json` bumps the version in `pyproject.toml` (the `python` release type
does this) and the project's own entry in `uv.lock`, in the same release PR, so
`uv lock --check` passes on it.

The `uv.lock` entry is addressed with an `extra-files` TOML updater:

```json
{
  "type": "toml",
  "path": "uv.lock",
  "jsonpath": "$.package[?(@.name.value=='my-package')].version"
}
```

Set `package-name` and the name in the filter to the project name as `uv.lock` spells it (lower case,
`-` for `_` and `.`). The filter reads `.name.value`, not `.name`: release-please's TOML updater parses
each value as an object that carries its position in the file, so a plain `@.name == 'x'` never
matches and the updater logs "No entries modified". This was checked against release-please 17.11.2 on
a real `uv.lock`: only the `version = "…"` line of the project's `[[package]]` table changed, the rest
of the file stayed byte-identical, and `uv lock --check` exited 0 afterwards. With `pyproject.toml`
bumped alone it exits 1 ("The lockfile at `uv.lock` needs to be updated"). The action bundles a
release-please 17.x; if a future action version stops matching, the release PR shows no `uv.lock` change
and the `uv lock --check` job on it goes red, which is the signal to look here.

That is why the workflow has no step that runs `uv lock` on the release PR branch: the PR would then
need a second commit pushed by the workflow, which (with the default token) starts no checks either.
If a repository needs it anyway (for example, a dependency group release-please cannot see), add a
caller job on `pull_request` for the release branch; do not add it to this workflow.

If the project is not a package (`[tool.uv] package = false`), `uv.lock` has no entry for it. Drop the
`extra-files` block. For a workspace whose `uv.lock` sits at the repository root while the package is in
a subdirectory, write the path with a leading slash (`/uv.lock`), which release-please resolves from
the repository root.

## No package (`simple`)

For infra and docs repositories the `simple` type keeps the version in `version.txt` (created on the
first release PR) beside `CHANGELOG.md`. Nothing else is bumped; the tag and release are the point.
To also bump a version that lives elsewhere (a Helm `values.yaml` image tag, a Dockerfile `ARG`), add
`extra-files` entries: a `yaml` or `json` entry with a `jsonpath`, or a plain path to a file with an
`x-release-please-version` comment on the line to change.

## Monorepo

[`examples/release-please/monorepo/`](../examples/release-please/monorepo) declares two packages, each
with its own version, changelog and tag (`my-api-v1.2.3`, `my-web-v0.4.0`, from each `package-name`;
`include-component-in-tag` is `true`). By default one release PR covers every package that changed; set
`"separate-pull-requests": true` for one PR per package. The manifest holds one entry per path.

Gate each package's job on its own path (see
[`examples/release-monorepo-caller.yml`](../examples/release-monorepo-caller.yml)):

```yaml
if: contains(fromJSON(needs.release.outputs.paths-released), 'packages/api')
env:
  TAG: ${{ fromJSON(needs.release.outputs.releases)['packages/api--tag_name'] }}
```

`extra-files` paths are relative to the package directory (`uv.lock` means `packages/api/uv.lock`);
prefix a path with `/` to name a file from the repository root. A package is released only when a
commit touched its directory.

## Before 1.0

Below 1.0.0 the default rules are not the ones most teams want, so the example configs state both
switches. They are keys in `release-please-config.json`, not inputs of the workflow:

| `bump-minor-pre-major` | `bump-patch-for-minor-pre-major` | `feat:` | `fix:` | `feat!:` / `BREAKING CHANGE` |
|---|---|---|---|---|
| `false` (release-please's default) | `false` | minor | patch | **major** (0.3.0 to 1.0.0) |
| `true` (**our examples**) | `false` | minor | patch | minor (0.3.0 to 0.4.0) |
| `true` | `true` | patch | patch | minor |

Our examples use the middle row: a breaking change before 1.0 bumps the minor version, so nothing
reaches 1.0.0 by accident. To release 1.0.0 on purpose, land a commit whose body has the footer `Release-As: 1.0.0`
(`git commit --allow-empty -m "chore: release 1.0.0" -m "Release-As: 1.0.0"`); the next release PR
proposes 1.0.0. The alternative, `"release-as"` in the config, **must be removed again right after the
release PR merges**, or every later release PR proposes the same version. From 1.0.0 on both switches have
no effect. For pre-release versions (`1.0.0-beta.1`) see release-please's `prerelease` strategy in its
[manifest documentation](https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md).

## Seed the version

The manifest holds the last released version of each package, and release-please bumps from it.

- **A new repository** with no release: seed `0.1.0` for a package whose `pyproject.toml` or
  `package.json` says `0.1.0` (the manifest and the file must agree), or `0.0.0` for `simple`, so the
  first `feat` proposes `0.1.0`.
- **A repository that already releases** (tags like `v0.3.0`): put that version in the manifest, make
  the project file say the same, and add `"bootstrap-sha": "<full sha of the commit tagged v0.3.0>"` to
  the config so the first changelog starts after it, not at the start of history. Remove
  `bootstrap-sha` once the first release PR has merged; release-please ignores it from then on.

## Migrate from a hand-written tag workflow

Take a repository that releases by hand: a developer bumps the version in `pyproject.toml`, pushes a
tag `vX.Y.Z` that must match, and a workflow on `push: tags` builds the wheel, runs a contract check
and publishes. Migrating changes who creates the tag and moves the publish job behind the release:

1. Add `release-please-config.json` (from `python-uv/`) and `.release-please-manifest.json` seeded
   with the current version, plus `bootstrap-sha` of the commit that carries the latest tag.
2. Add `.github/workflows/release.yml` from the example caller.
3. Move the old workflow's job into the caller as a job gated on the release, and delete the old
   workflow file (its `on: push: tags` trigger would otherwise run too):

```yaml
# Before: .github/workflows/release-wheel.yml
on:
  push:
    tags: ["v*.*.*"]
jobs:
  build-and-publish:
    steps:
      - uses: actions/checkout@<sha>
      # ... build, tag-vs-pyproject check, contract check, publish

# After: in .github/workflows/release.yml, beside the `release` job
jobs:
  release:
    uses: datacrew-space/ci-workflows/.github/workflows/release.yml@<commit-sha>
    # ...as in the example caller
  build-and-publish:
    needs: release
    if: needs.release.outputs.release-created == 'true'
    steps:
      - uses: actions/checkout@<sha>
        with:
          ref: ${{ needs.release.outputs.sha }}
      # ... the same steps as before
```

In the steps, `${GITHUB_REF_NAME}` was the tag; it is now `main`. Read the tag from
`needs.release.outputs.tag-name` and the version from `needs.release.outputs.version`, passed through
`env:` (never interpolated into `run:`). The "tag disagrees with `pyproject.toml`" check can stay as a
guard (the example caller shows it), but it can no longer fail through a typo, because release-please
writes both. Secrets, `permissions: contents: read` and the contract-check and publish steps stay as
they were.

The first release after migrating is a normal release PR: merge it and the gated job publishes that
version. To rehearse in a repository, see [Demonstrate it](#demonstrate-it).

## Demonstrate it

What a maintainer checks in the first adopting repository. The unit tests in
[`tests/test_release_workflow.py`](../tests/test_release_workflow.py) pin the workflow's shape; they do
not run it.

1. Merge a `fix:` PR. The release workflow opens a release PR with a patch bump, a changelog entry,
   and (Python) `pyproject.toml` and `uv.lock` both changed; `uv lock --check` passes on it and the
   required checks run on it (needs the token).
2. Merge that release PR. The tag and release appear, and the `publish` job runs, once, with that
   version.
3. Merge a `feat:` PR, then its release PR: the minor version bumps.
4. Merge only a `docs:` or `chore:` PR: no release PR opens or changes, `release-created` is `'false'`
   and the `publish` job is skipped.
5. Check that no workflow started from the tag push when `RELEASE_PLEASE_TOKEN` is unset, and that none
   duplicated the publish when it is set.
