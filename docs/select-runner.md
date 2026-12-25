# Select runner

`select-runner.yml` picks the runner for a run. Trusted accounts on a private repository use your
self-hosted machines; everything else uses GitHub-hosted `ubuntu-latest`. Pass its `runs-on` output to
your own jobs and to the `runs-on` input of the shared workflows.

Why the rule is what it is, and why a hosted run that never starts is often intended:
[ADR 0002](adr/0002-workflows-run-on-your-own-runners-for-trusted-accounts.md).

## Rule

Self-hosted is chosen only when **all** of these hold:

1. the repository is `private`, or it is `public` or `internal` and the variable `CI_RUNNER_GATE` is
   `enforced` (missing or unknown visibility gives hosted);
2. the caller supplied `trusted-runs-on`, a JSON string or a non-empty JSON list of strings;
3. the event is `push`, `pull_request`, `workflow_dispatch` or `release`;
4. `github.actor` and `github.triggering_actor` are both in `trusted-actors`;
5. for a pull request: its author is in `trusted-actors` and its head branch is in the same repository.

Anything else, including malformed JSON or a missing value, gives `"ubuntu-latest"`. Logins compare
case-insensitively. A re-run by someone else changes `triggering_actor`, so an outsider re-running a
trusted run is hosted.

`renovate[bot]` counts as trusted whenever your trusted list is not empty, so you do not list it (ADR 0002,
addendum 2026-12-23). The other conditions still apply to it. It has no label of its own, so under
`local-runners:` its pull requests are hosted.

## Set it in config.yaml

Instead of passing inputs in the workflow file, put the same two values in your repository's
`config.yaml`:

```yaml
runners:
  self-hosted: [self-hosted, linux]          # a label, or a list of labels
  trusted-actors: [octocat, hubot]  # or a block list, one "- login" per line
```

- An input you do set (`trusted-runs-on`, or `trusted-actors` other than `[]`) wins over the file.
- Other keys in `config.yaml` are ignored, so it can hold anything else your repository keeps there.
- The file is read from the **base commit** of a pull request, and from the pushed commit for other
  events. A pull request cannot edit its own entry.
- Only this shape is read. A tab, a repeated key, an unknown key under `runners:` or a value that is
  not a plain list or label gives no values from the file, so the answer is hosted. Check the log line:
  it names the first failed condition, such as `no-valid-self-hosted-label`.
- No file, or no `runners:` block, changes nothing: hosted unless you pass inputs.

### One runner per person

When each person has their own machine, map each login to its own label instead. The work of each
person then runs on their runner, never on someone else's:

```yaml
local-runners:
  octocat: [self-hosted, linux]
  hubot: [self-hosted, linux, hubot-box]   # hubot registers a runner with this extra label
```

- Self-hosted is chosen under the same rules as above (visibility rule, allowed event, actor and
  triggering actor listed). The label is the **owner's**: the pull request author for a
  `pull_request` event, the actor otherwise. If `hubot` re-runs a pull request by `octocat`, it runs
  on `octocat`'s label.
- Logins compare case-insensitively. A repeated login, a name that is not a GitHub login, a tab, an
  empty or unusable label, or a repeated `local-runners:` block gives no values: hosted.
- When `local-runners:` is present and the `trusted-actors` input is `[]`, this form is used and
  the `trusted-runs-on` input and the `runners:` block are ignored. A `trusted-actors` input that is set
  turns it off and the flat form above applies.
- To add a person: they add their own line, and register a runner for the repository that carries the
  label they chose. Registering the runner happens in GitHub, outside this file. Give each person's
  label something only their runner has, or one person's jobs can land on another's machine.

## Interface

| Input | Default | Meaning |
|---|---|---|
| `trusted-runs-on` | `''` | JSON `runs-on` for self-hosted runs, for example `'["self-hosted","linux"]'`. Empty means the `config.yaml` value, else always hosted |
| `trusted-actors` | `'[]'` | JSON array of logins, for example `'["trusted-user"]'`. `[]` means the `config.yaml` value |
| `select-runs-on` | `''` | JSON `runs-on` for the selector job itself, for example `${{ vars.CI_RUNS_ON }}`. Used only when the repository is private; empty or a public repository means `ubuntu-latest` |
| `tooling-ref` | `main` | Commit SHA of this repository to take `scripts/select_runner.py` from |

Output `runs-on`: a JSON string or list, `"ubuntu-latest"` by default. Use it as
`runs-on: ${{ fromJSON(needs.runner.outputs.runs-on) }}` in your own jobs, and as
`runs-on: ${{ needs.runner.outputs.runs-on }}` for a shared workflow input (they take JSON).

The selector job has `contents: read` only. It runs on the caller's own pool when the caller passes
`select-runs-on: ${{ vars.CI_RUNS_ON }}` and the repository is private (ADR 0002, rule 5), so a repository
without hosted minutes still starts. In a public repository it stays on `ubuntu-latest` whatever the input
says (rule 3). That is safe because the job runs only code from this repository at the pinned `tooling-ref`
plus `config.yaml` from the base commit. Actor and pull request
values reach the script through `env`, never by interpolation into a shell, and are never logged; the log
shows only `hosted` or `self-hosted` and the name of the first condition that failed.

## Public and internal repositories

A fork's pull request carries its own workflow files, so the runner itself must refuse untrusted accounts,
in its job-started hook (`ACTIONS_RUNNER_HOOK_JOB_STARTED`), before any step runs.

1. Give every self-hosted runner the repository can reach such a hook, not only the ones with your label.
2. Test each where it is deployed: `python scripts/check_runner_gate.py --trusted LOGIN -- HOOK`.
   A hook that only logs fails.
3. When all pass, an admin sets the repository or organization variable `CI_RUNNER_GATE` to `enforced`.

The variable is a declaration; nothing verifies it for you. Remove it if a runner stops enforcing. Keep
GitHub's approval requirement for fork pull request workflows on as well.

## Gate on the selector

Copy [`examples/select-runner-caller.yml`](../examples/select-runner-caller.yml). Its `ci-ok` lists the
selector in `needs` and fails unless the selector's result is `success`. Without that, a skipped or failed
selector leaves its dependents skipped, and a gate that only fails on `failure` would pass (see #67).

## Limits

- **A workflow sees the account, not the token.** A trusted account's token used by someone else looks
  trusted.
- **In a public repository a pull request can edit this check.** A pull request on `pull_request` runs the
  caller file from its own branch, so it can change the inputs or drop the selector. This workflow only
  routes honest runs; see [Public and internal repositories](#public-and-internal-repositories).
- The visibility comes from the event payload (`github.event.repository.visibility`). If a payload ever
  omits it, the answer is hosted.
