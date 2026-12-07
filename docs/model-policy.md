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

## Fallback to house (or another Anthropic-compatible model)

When the primary Claude token is exhausted (usage limit or auth failure), the workflow retries once
against another Anthropic Messages API-compatible endpoint. The fallback is opt-in via
`fallback-base-url`; the model defaults to `claude-house`, the registry alias for the house model.
Claude Code's gateway discovery filters `/v1/models` ids for "claude" or "anthropic", so the bare
`house` handle is not selectable.

| Property | Value |
|---|---|
| Model | `claude-house` by default; set `fallback-model` for another handle |
| Endpoint | Anthropic Messages API-compatible (`/v1/messages`); the public gateway must expose that route |
| Advisor | None (the fallback model has no advisor tier) |
| Sub-agents | `CLAUDE_CODE_SUBAGENT_MODEL: haiku`; the fallback model ignores it |
| Trigger | Primary step fails AND the fallback health gate passes |
| Health gate | `GET /v1/models` must list the requested model before attempting |
| Auth | Optional `FALLBACK_AUTH_TOKEN` sent as `Authorization: Bearer`; the public gateway requires it |

Caller usage:

```yaml
uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@<sha>
with:
  fallback-base-url: 'https://llm.datacrew.space'
  fallback-model: claude-house
  # ... other inputs ...
secrets:
  FALLBACK_AUTH_TOKEN: ${{ secrets.HOUSE_GATEWAY_TOKEN }}
```

For a trusted LAN endpoint, omit `FALLBACK_AUTH_TOKEN`. The fallback runs the same prompt, tool
permissions, and verdict-file contract as the primary step. Only the model and endpoint change. If
the fallback also fails, the outcome is a tooling failure, reported on the PR.

`tests/test_model_policy.py` exempts fallback steps (id ending in `-fallback`) from the Sonnet/Opus
requirement and instead asserts they use `inputs.fallback-model` with no `--advisor`.
