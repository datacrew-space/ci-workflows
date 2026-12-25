# Python CI for uv projects

A reusable workflow, a base pre-commit config and a base ruff config, so every Python repository
lints and tests the same way. The code-review loop and the public-repo guards are separate; this is
the lint and test foundation under them.

| Piece | Path |
|---|---|
| Reusable workflow (`lint`, `test`) | `.github/workflows/python-ci.yml` |
| Base pre-commit config | `configs/python-pre-commit.yaml` |
| Base ruff rules | `configs/ruff-base.toml` |
| Copy-and-edit scaffold | `examples/python-uv-repo/` |

## Adopt it

1. Copy the four files of [`examples/python-uv-repo/`](../examples/python-uv-repo) into your repository
   (the README there lists where each goes).
2. Pick one reviewed commit SHA of this repository. Replace **both** `<commit-sha>` placeholders in
   `ci.yml`: the `uses:` ref and `tooling-ref`.
3. Create the pre-commit secret baseline once: `uvx detect-secrets scan > .secrets.baseline`.
4. Run `uvx pre-commit run --all-files` and fix or grandfather what the new rules report (see
   [Ruff](#ruff)), then commit.
5. Make `ci-ok` the one required status check.

## The reusable workflow

Three jobs. `lint` runs `pre-commit run --all-files` at the repository root. `test` runs
`uv sync` then `pytest` in `working-directory`. `classify` runs only when `skip-paths` is set (see
[Skipping docs-only pull requests](#skipping-docs-only-pull-requests)).

| Input | Default | Meaning |
|---|---|---|
| `skip-paths` | `""` | Path patterns, one per line, for files that are not code. A pull request whose changed files all match skips `lint` and `test`, shown as skipped (see [Skipping docs-only pull requests](#skipping-docs-only-pull-requests)). Empty never skips |
| `run-test` | `true` | Run the `test` job. `false` skips it and leaves `lint` running (see [Keeping your own test job](#keeping-your-own-test-job)) |
| `runs-on` | `"ubuntu-latest"` | **JSON** label or label array for every job |
| `python-version` | `3.13` | Python for uv |
| `uv-version`, `pre-commit-version` | pinned | Tool versions, pinned so runs are reproducible |
| `working-directory` | `.` | Directory with `pyproject.toml` and `uv.lock`, for `test` |
| `sync-args` | `--locked` | Arguments for `uv sync`. `--locked` fails on a stale `uv.lock`. uv installs only the `dev` group by default, so name any other group: `--locked --group development` |
| `pytest-args` | `-q --tb=short` | Arguments for pytest (shell-style quoting works) |
| `skip-hooks` | empty | Hook ids to skip in CI (`SKIP`), for hooks the `test` job already runs |
| `node-version` | empty | Installs Node.js in `lint` for hooks that run `node` or `npx` |
| `env` | empty | Plain environment for both jobs, one `NAME=value` per line (see below) |
| `index-names` | empty | Token-gated uv indexes to authenticate (see below) |
| `infisical-domain`, `infisical-project-slug`, `infisical-env-slug`, `index-token-path`, `index-token-name` | `prod`, `/`, `PACKAGES_INDEX_TOKEN` for the last three | Where the index token lives |
| `tooling-ref` | empty | Commit whose `configs/ruff-base.toml` the lint job compares your copy to. In `datacrew-space` repositories, also the commit of the [licence check](license.md). Empty skips both |
| `ruff-base-path` | `ruff-base.toml` | Where your copy lives |

Optional secrets: `INFISICAL_CLIENT_ID`, `INFISICAL_CLIENT_SECRET`, needed only with `index-names`.

Built in, each because a repository once needed it: read-only token, `persist-credentials: false`,
a timeout on every job, scratch files in `RUNNER_TEMP`, uv HTTP retries, a pre-commit environment
cache with retried `install-hooks` (the hook run itself is never retried), and the uv cache only on
GitHub-hosted runners. The pre-commit cache is used on every runner kind, because ephemeral
self-hosted runners start without hook environments too. `lint` activates a venv of
`python-version`, so `language: system` hooks that run `python` get that Python.

### Environment: `env` and private indexes

A caller's workflow-level `env:` does not reach a called workflow. Pass plain values (for example
dummy settings a test collection validates) in `env`, one `NAME=value` per line. Lines that would set
runner-control variables (`GITHUB_*`, `RUNNER_*`, `PATH`, `BASH_ENV`, `UV_INDEX_*` and similar) fail the
job. Never put a secret in `env`.

For packages from a token-gated `[[tool.uv.index]]`, list the index names in `index-names`
(comma-separated, as written in `pyproject.toml`) and pass the Infisical machine identity as secrets.
Both jobs fetch `index-token-name` from `index-token-path` and set `UV_INDEX_<NAME>_USERNAME=__token__`
and `UV_INDEX_<NAME>_PASSWORD`, with the name converted the way uv does (upper case, other characters
to `_`). The token is masked, but the pull request's own hooks and tests run with it in the
environment, so this belongs on private repositories only, like self-hosted runners.

### The `ci-ok` gate lives in the caller

A job of a called workflow is reported as `<caller job> / <job>`. A gate defined inside the reusable
workflow would therefore rename the required status check in every repository. So the caller defines
`ci-ok`, `needs` the call and any repository-specific jobs, and branch protection requires only
`ci-ok`. The scaffold's gate uses `if: always()` and fails when a needed job failed or was cancelled;
a gate that is skipped counts as a pass.

### Keeping your own test job

A repository whose tests need setup the shared `test` job cannot do (a private wheel installed before
`uv sync`, service containers) passes `run-test: false`, uses the shared `lint`, and keeps its own
test job. Its `ci-ok` must `needs` both the called-workflow job and its local test job, so neither
can be missing from the gate. With `run-test: false` the shared `python / test` reports as skipped;
keep `ci-ok` failing only on `failure` or `cancelled` (as the scaffold's gate does), because a
skipped job must not fail it. The shared workflow adds no pre-sync scripts or services.

### Skipping docs-only pull requests

Set `skip-paths` to the patterns of files that are not code:

```yaml
    with:
      skip-paths: |
        *.md
        docs/*.png
```

On a pull request, the `python / classify` job lists the changed files (through the compare API, with
the job's read-only token). If every file matches a pattern, `python / lint` and `python / test` are
skipped as jobs, so the checks list shows them as skipped, and the classify job's summary says which
case applied and which patterns matched.

- Any file that matches no pattern runs both jobs, and the summary names that file.
- A rename counts both its old and new path, so moving code under a skipped path runs both jobs.
- Pushes, manual runs and an empty `skip-paths` never skip. `classify` then shows as skipped.
- Only pull requests to the default branch can skip. A stacked pull request is compared with its
  parent branch, and retargeting it reruns nothing, so it would keep a green `ci-ok` it earned against
  the parent.
- A change of 300 or more files runs both jobs, because the compare API lists at most 300.
- An API error fails `classify`, so the gate goes red. It never skips. Lint and test still run.
- The caller's `python` job reports `success` when lint and test were skipped this way, so `ci-ok`
  never has to accept a skipped needed job.

**Patterns.** A pattern is a bash pattern matched against the whole path:

- `*` and `?` also match `/`, so `docs/*` matches `docs/conf.py` and any code under `docs/`. Prefer
  extensions (`*.md`, `docs/*.png`).
- Matching is case-sensitive: `*.md` does not match `README.MD`.
- There is no brace expansion (`*.{png,jpg}` matches nothing; list each one) and no gitignore-style
  `!` negation. A line starting with `#` is a comment, but a `#` after a pattern is part of it.
- extglob is on, so `!(…)` matches everything the inner pattern does not, and a lone `*` matches every
  file: either one turns the skip on for code.

**What a skip also skips.** `lint` runs every pre-commit hook, including the secret scanners
(`detect-secrets`, `detect-private-key`). A skipped pull request is not scanned until it reaches the
default branch, after it is public. A repository that relies on lint for secret scanning should also
run the [guards workflow](guards.md), which a docs-only pull request does not skip.

**Runner.** `classify` calls the GitHub CLI (`gh`). On a self-hosted runner without it, every pull
request that sets `skip-paths` fails `classify` and turns the gate red.

Do not use `paths-ignore` (or `paths`) on the caller's `pull_request` trigger instead. The workflow
would not run at all, so the required `ci-ok` never reports and the pull request cannot merge.

### Runners and billing

`runs-on` defaults to GitHub-hosted `ubuntu-latest`. If your account cannot use hosted runners (for
example billing is blocked), a job that cannot start looks like a red or stuck check, not a test
failure. Set a repository variable, for example `CI_RUNS_ON` to `["self-hosted","linux"]`, and pass
`runs-on: ${{ vars.CI_RUNS_ON || '"ubuntu-latest"' }}`, as the scaffold does. The value is JSON, so a
single label needs its quotes. In a **public** repository pass the selector's output instead, and set the
variable `CI_RUNNER_GATE` only when the runner itself refuses untrusted accounts (see
[select-runner.md](select-runner.md)): a pull request from a fork could otherwise run code on it. A job that died at setup did not pass.

## Pin to a commit SHA

Pin the `uses:` ref and `tooling-ref` to the same full commit SHA, never `@main`: the workflow runs in
your repository with your token. Updating is one reviewed change per repository, a new SHA in both
places. While this repository's own pull request is open, a consumer may pin the pull request's head
commit; bump it to the merged commit afterwards.

To have Renovate bump all the pins together (`uses`, `tooling-ref` and the pre-commit `rev`), extend the
shared preset; see [renovate.md](renovate.md). When a bump changes `configs/ruff-base.toml`, the lint
job's copy check fails until you copy the new file over yours.

## Pre-commit

pre-commit cannot include another file, so `configs/python-pre-commit.yaml` is a scaffold you copy and
own. Hook versions are pinned. The slots you edit are marked with comments. Hook `rev`s are release
tags, which an upstream can move, while actions in the workflow are pinned to commit SHAs; pin a
hook to a SHA if your repository needs that guarantee.

### The vendor exclude slot

Vendored or third-party code is copied byte for byte, often with a hash manifest and a test. No hook
may rewrite it. The top-level `exclude` in the config applies to **every** hook and defaults to
`(^|/)(vendor|third_party)/`. Extend that regex for other directories (`generated/`, a fixture dir with
deliberate bad whitespace). A hook-level `exclude` is not enough: you would have to repeat it on every
hook, and a hook you forget rewrites the files.

The ruff base does the same with `extend-exclude = ["**/vendor/**", "**/third_party/**"]` and
`force-exclude = true`. Without `force-exclude`, ruff lints a file it was passed explicitly, which is
how pre-commit passes files, even when the file is excluded.

### Secrets

`detect-secrets` scans every file, **including workflow files**, because a hardcoded credential in a
workflow is a common mistake. Only lines that pin a commit SHA (`uses:` or `tooling-ref:`) are skipped,
since the entropy plugins flag SHAs. Use `${{ secrets.NAME }}` instead of a literal value.

## Ruff

`configs/ruff-base.toml` pins an explicit rule set (`E4 E7 E9 F BLE S110 S112 ASYNC T20 TRY002 TID251 I UP`, line
length 120, `py313`) instead of ruff's default, which changes between releases. Ruff cannot extend a
URL, so each repository keeps a byte-identical copy as `ruff-base.toml`, and its own `ruff.toml` does
`extend = "ruff-base.toml"`.

- Add rules with `extend-select`. **Never write `select =`** in `ruff.toml`: it replaces the base.
- Grandfather existing violations in `[lint.extend-per-file-ignores]`, one file per line. The table
  may only shrink. Never use a repository-wide `ignore` for a base rule.
- When the new rules report their first large number, the checker is what is under test: cluster the
  findings, then baseline. Do not silence the rule.
- Pass `tooling-ref` and the lint job fails when your copy differs from the pinned upstream file.
- **Logging:** `TID251` bans `logging`, `logging.handlers`, `logging.config`, `loguru` and `structlog`:
  every repository logs through the shared logging package. List legacy files in
  `[lint.extend-per-file-ignores]` with `TID251`, and shrink the list. The shared logging package
  itself wraps `logging`, so it lists its own source files there.
- Keep the ruff version in your dev dependencies equal to the `ruff-pre-commit` `rev`.

## Changing the base

A change to a base file is a pull request here, followed by a SHA bump in each consumer. Keep
`examples/python-uv-repo/` copies equal to `configs/`; a test enforces it.
