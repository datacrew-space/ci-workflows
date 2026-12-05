# Model policy for CI agents

Every `claude-code-action` step in this repository's reusable workflows runs the same way:

| Role | Model | Set by |
|---|---|---|
| Main agent | Sonnet | `--model sonnet` in `claude_args` |
| Advisor | Opus | `--advisor opus` in `claude_args` |
| Sub-agents | Haiku | `CLAUDE_CODE_SUBAGENT_MODEL: haiku` in the step's `env:` |

The steps are the reviewer, the responder, the mention agent and the issue implementer.
`tests/test_model_policy.py` fails if any `claude-code-action` step in `.github/workflows/` lacks one
of the three.

Notes:

- Aliases (`sonnet`, `opus`, `haiku`) follow the current recommended model for each tier. Pin a full
  model ID in the workflows if a run must not change when a new model ships.
- An agent file's own `model:` field outranks `CLAUDE_CODE_SUBAGENT_MODEL`. The prompt templates here
  use `model: inherit`, so a sub-agent follows the main model unless it is spawned with a model of its
  own. Do not set `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`.
- `--advisor` exits with an error if the advisor ranks below the main model or the provider does not
  support it. The reviewer and responder steps are `continue-on-error`, so a failure shows as a
  tooling failure on the PR, not a review result.
- Callers pin these workflows by commit SHA, so a change reaches a consumer repository only after it
  bumps its pin.

## Fallback to local model (Qwen4)

When the primary Claude token is exhausted (usage limit or auth failure), the workflow retries once
against a locally-served model. The fallback is opt-in via the `fallback-base-url` input:

| Property | Value |
|---|---|
| Model | `qwen4-35b-a3b` (Qwen4 35B MoE, A3B active) |
| Endpoint | Anthropic Messages API-compatible (`/v1/messages`) |
| Advisor | None (local model has no advisor tier) |
| Sub-agents | Haiku (same env var; the local model ignores it) |
| Trigger | Primary step fails AND classify identifies usage/auth failure |
| Health gate | `GET /v1/models` must list `qwen4-35b-a3b` before attempting |
| Auth | Dummy `anthropic_api_key` satisfies the action's launch check; the gateway ignores it |

Caller usage:

```yaml
uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@<sha>
with:
  fallback-base-url: 'http://HOST:PORT'
  # ... other inputs ...
```

The fallback runs the same prompt, tool permissions, and verdict-file contract as the primary step.
Only the model and endpoint change. If the fallback also fails, the outcome is the same as a primary
failure (tooling failure, reported on the PR).

`tests/test_model_policy.py` exempts fallback steps (id ending in `-fallback`) from the Sonnet/Opus
requirement and instead asserts they use `--model qwen4-35b-a3b` with no `--advisor`.
