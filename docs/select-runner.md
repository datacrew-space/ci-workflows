# Select runner

`select-runner.yml` picks the runner for a run. Trusted accounts on a private repository use your
self-hosted machines; everything else uses GitHub-hosted `ubuntu-latest`. Pass its `runs-on` output to
your own jobs and to the `runs-on` input of the shared workflows.

## Rule

Self-hosted is chosen only when **all** of these hold:

1. the repository visibility is exactly `private` (public, internal and missing all give hosted);
2. the caller supplied `trusted-runs-on`, a JSON string or a non-empty JSON list of strings;
3. the event is `push`, `pull_request` or `workflow_dispatch`;
4. `github.actor` and `github.triggering_actor` are both in `trusted-actors`;
5. for a pull request: its author is in `trusted-actors` and its head branch is in the same repository.

Anything else, including malformed JSON or a missing value, gives `"ubuntu-latest"`. Logins compare
case-insensitively. A re-run by someone else changes `triggering_actor`, so an outsider re-running a
trusted run is hosted.

## Set it in config.yaml

Instead of passing inputs in the workflow file, put the same two values in your repository's
`config.yaml`:

```yaml
runners:
  self-hosted: [self-hosted, linux]          # a label, or a list of labels
  trusted-actors: [jaewilson07, alix-at-dc]  # or a block list, one "- login" per line
```

- An input you do set (`trusted-runs-on`, or `trusted-actors` other than `[]`) wins over the file.
- Other keys in `config.yaml` are ignored, so it can hold anything else your repository keeps there.
- The file is read from the **base commit** of a pull request, and from the pushed commit for other
  events. A pull request cannot edit its own entry.
- Only this shape is read. A tab, a repeated key, an unknown key under `runners:` or a value that is
  not a plain list or label gives no values from the file, so the answer is hosted. Check the log line:
  it names the first failed condition, such as `no-valid-self-hosted-label`.
- No file, or no `runners:` block, changes nothing: hosted unless you pass inputs.

## Interface

| Input | Default | Meaning |
|---|---|---|
| `trusted-runs-on` | `''` | JSON `runs-on` for self-hosted runs, for example `'["self-hosted","linux"]'`. Empty means the `config.yaml` value, else always hosted |
| `trusted-actors` | `'[]'` | JSON array of logins, for example `'["trusted-user"]'`. `[]` means the `config.yaml` value |
| `tooling-ref` | `main` | Commit SHA of this repository to take `scripts/select_runner.py` from |

Output `runs-on`: a JSON string or list, `"ubuntu-latest"` by default. Use it as
`runs-on: ${{ fromJSON(needs.runner.outputs.runs-on) }}` in your own jobs, and as
`runs-on: ${{ needs.runner.outputs.runs-on }}` for a shared workflow input (they take JSON).

The selector job runs on a GitHub-hosted machine and has `contents: read` only. Actor and pull request
values reach the script through `env`, never by interpolation into a shell, and are never logged; the log
shows only `hosted` or `self-hosted` and the name of the first condition that failed.

## Gate on the selector

Copy [`examples/select-runner-caller.yml`](../examples/select-runner-caller.yml). Its `ci-ok` lists the
selector in `needs` and fails unless the selector's result is `success`. Without that, a skipped or failed
selector leaves its dependents skipped, and a gate that only fails on `failure` would pass (see #67).

## Limits

- **A workflow sees the account, not the token.** A trusted account's token used by someone else looks
  trusted.
- **In a public repository a pull request can edit this check.** A pull request on `pull_request` runs the
  caller file from its own branch, so it can change the inputs or drop the selector. This workflow does
  not replace keeping self-hosted runners off public repositories: register them only for private
  repositories, and never attach them to a runner group a public repository can use.
- The visibility comes from the event payload (`github.event.repository.visibility`). If a payload ever
  omits it, the answer is hosted.
