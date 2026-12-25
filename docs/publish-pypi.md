# Publish a Python package to PyPI

Every repository publishes the same way, and the only choice it makes is whether to publish at all: the
repository variable `PYPI_PUBLISH_ENABLED`. The build, the checks and the upload command live here.

| Piece | Path |
|---|---|
| Build and check (reusable workflow) | `.github/workflows/python-package.yml` |
| Upload (composite action) | `actions/publish-pypi/action.yml` |
| Checks on the built files | `scripts/check_dist.py` |
| Caller, the same in every repository | `examples/publish-pypi-caller.yml` |

## Why the upload is a job in the caller's file

PyPI's trusted publishing [does not accept a reusable workflow](https://docs.pypi.org/trusted-publishers/troubleshooting/)
as the publisher. The upload job is therefore written in the repository's own `publish.yml`, and PyPI
registers that file. Its only step is an action from here, so the logic is still in one place. The action
runs `uv publish`, because the `pypa/gh-action-pypi-publish` action does not support being called from another action.

`uv publish` does not create [attestations](https://docs.pypi.org/attestations/), so uploads carry none.

## What a run does

1. **Start.** A GitHub release is published, or somebody starts the workflow by hand.
2. **Runner.** `select-runner.yml` picks it by account ([select-runner.md](select-runner.md)).
3. **Build.** On a tag, wait up to 30 minutes for `ci-ok` to be green on the tagged commit; red stops the
   run. Build with uv and no cache. Check that there is one sdist and at least one wheel, that they agree on name and
   version, that the tag is exactly `v` plus that version, and that no dependency is a direct URL.
4. **Upload.** Only on a tag, from the `pypi` environment. Files already on PyPI are skipped.

A run on a branch does steps 1 to 3 without the tag and `ci-ok` checks, and skips the upload. Use it to
rehearse: the tag freezes the pin in `publish.yml`, so a fault in the shared code found after tagging needs a
new version.

The tag must contain `publish.yml`. PyPI never accepts the same file name twice, so a bad release is
replaced by a new version. If an upload stops half way, re-run the failed job.

**A release made by release-please with the default token starts nothing**, because GitHub starts no workflow
for events made with `GITHUB_TOKEN`. Give release-please a `RELEASE_PLEASE_TOKEN` ([release.md](release.md)),
or start the run on the tag: `gh workflow run publish.yml --ref vX.Y.Z`.

## Turn it on

Copy the caller to `.github/workflows/publish.yml`, pin the SHA and merge it. It does nothing until the owner
has done these, in this order:

1. **Environment.** Settings, Environments: create `pypi`, limited to `v*` tags. A required reviewer is
   optional.
2. **PyPI.** Add a trusted publisher to the project, or a "pending publisher" when the project does not exist
   yet: the repository's owner and name, workflow `publish.yml`, environment `pypi`. Renaming either one breaks the upload.
3. **Switch.** Set the repository variable `PYPI_PUBLISH_ENABLED` to `true`.
4. **Rehearse.** Run the workflow by hand on `main` and see `build` pass and `publish` skipped.

To stop publishing, delete the variable.

A check that belongs to one package, such as "never depend on this name", is a test in that repository.
Do not add it to `publish.yml`: the file stays the same everywhere.

## The build workflow's interface

| Input | Default | Meaning |
|---|---|---|
| `runs-on` | `"ubuntu-latest"` | JSON label or label array |
| `required-check` | `ci-ok` | Check that must be green on the tagged commit. Empty skips it |
| `python-version`, `uv-version` | `3.13`, pinned | Tool versions |
| `working-directory` | `.` | Directory of the package |
| `tooling-ref` | `main` | Commit of this repository; keep it equal to the `uses:` pin |

| Output | Meaning |
|---|---|
| `name`, `version` | From the built files |
| `artifact` | Workflow artifact that holds them; pass it to the action |
| `publish` | `'true'` only on a tag that passed every check |
