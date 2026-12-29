# ci-workflows

Reusable GitHub Actions workflows from [DataCrew](https://github.com/datacrew-space). They give a repository the habits of a careful team: a second pair of eyes on every pull request, checks that run the same way everywhere, and a path from a ready pull request to a merge.

You call them from a small workflow file in your own repository. Each one is a `workflow_call` workflow that you pin by commit SHA, so nothing changes under you until you bump the pin. This repository reviews its own pull requests with the same review loop.

## How a pull request moves

```mermaid
flowchart LR
    draft["Draft PR"] -->|"add the ready-for-review label<br/>and ci-ok is green"| ready["Marked ready"]
    ready --> review["Reviewer agent<br/>posts a review"]
    review -->|"approved"| green["Green: ready to merge"]
    review -->|"changes requested"| fix["Responder agent<br/>may push small fixes"]
    fix --> again["One more review"]
    again --> green
    again -->|"still not right"| red["Red + needs-human label"]
    green -->|"automerge label"| merged["Merged when required<br/>checks pass"]
```

The label names above are the defaults, and each one is an input you can change. A draft is not reviewed: the review starts when the PR is ready for review.

## Start here

1. Open the [`set-up-ci-flows`](skills/set-up-ci-flows/SKILL.md) skill. It walks you through each step, says which ones a script or agent can do and which only the owner can, and ends with a check that a real review happened.
2. Or copy a caller from [`examples/`](examples) (the review loop's is [`examples/caller.yml`](examples/caller.yml)) into `.github/workflows/` and fill in the placeholders. Pin the `uses:` ref and `tooling-ref` to the same commit SHA.

Connecting a secrets manager is its own skill, [`connect-secrets-manager`](skills/connect-secrets-manager/SKILL.md). Setting up tickets (triage labels and agent guides) is [`set-up-tickets`](skills/set-up-tickets/SKILL.md).

The review loop needs three GitHub Apps and a few secrets before it can run, so read [the review loop guide](docs/review-loop.md) before you merge the caller.

## What is in here

Each row is one reusable workflow in [`.github/workflows/`](.github/workflows). Pick the ones you want; they don't depend on each other.

| Workflow | What it does |
|---|---|
| `claude-code-review.yml` | The review loop in the diagram above |
| `ready-when-green.yml` | Marks a labelled draft ready once its `ci-ok` check is green |
| `auto-merge.yml` | Arms GitHub auto-merge on a ready PR that carries the `automerge` label |
| `dispatch-ready-issues.yml` | Hands each open issue labelled `ready-for-agent`, with no open blockers, to an implementer agent |
| `claude-mention.yml`, `letta-code.yml` | Let someone with access summon an agent by mentioning it |
| `python-ci.yml` | Lint and test for a Python project that uses uv |
| `guards.yml`, `go-public.yml` | Keep private information out of a public repository, and check one before it goes public |
| `release.yml`, `continuous-deployment.yml` | Release PRs with release-please, and promoting a green commit to a deploy branch |
| `pr-title.yml`, `select-runner.yml` | Check PR titles follow Conventional Commits, and pick a runner |

The details live in [`docs/`](docs): [the review loop](docs/review-loop.md), [the other pieces](docs/factory-pieces.md), [design notes](docs/design-notes.md), [guards](docs/guards.md), [Python CI](docs/python-ci.md), [releases](docs/release.md), [continuous deployment](docs/infra-deploy.md), [Renovate preset](docs/renovate.md), [docs hooks](docs/docs-hooks.md), [primitives index](docs/primitives.md) and [finding upstream pieces](docs/find-upstream.md).

## Skill: configure a repository's CI

[`skills/configure-repo-ci/`](skills/configure-repo-ci/SKILL.md) is an agent skill that applies these
conventions to another repository: the `ci-ok` gate, pre-commit as the lint definition, per-role
GitHub Apps and tokens, the review loop, legible run logs, and the known variations and drift seen
across repositories. Copy the folder into your agent's skills directory.

## Develop

```bash
pip install pytest pyyaml
python -m pytest tests -q
bash tests/test-classify-claude-review.sh   # needs jq
```

## Claude Code settings

Shared user settings and a bootstrap script to apply them: [`docs/claude-settings.md`](docs/claude-settings.md).
