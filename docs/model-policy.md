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
| Sub-agents | None for the reviewer; the responder's fallback still uses `CLAUDE_CODE_SUBAGENT_MODEL: haiku`, which the fallback model ignores |
| Trigger | Primary step fails AND the fallback health gate passes |
| Health gate | `GET /v1/models` must list the requested model before attempting; a 401/403 skips with `unauthorized-no-token` (no credential wired) or `unauthorized-bad-token` (the credential the probe sent was rejected) |
| Auth | `FALLBACK_AUTH_TOKEN` sent as `Authorization: Bearer`; the public gateway requires it and rejects a wrong-shaped value with `401 {"detail":"Invalid token: Not a dc_ token"}` |

Caller usage:

```yaml
uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@<sha>
with:
  fallback-base-url: ${{ vars.HOUSE_GATEWAY_BASE_URL }}
  fallback-model: claude-house
  # ... other inputs ...
secrets:
  FALLBACK_AUTH_TOKEN: ${{ secrets.HOUSE_GATEWAY_TOKEN }}
```

For a trusted LAN endpoint, omit `FALLBACK_AUTH_TOKEN`. The reviewer fallback is a single-shot
`POST /v1/messages` call: it sends the PR diff and the reviewer rules, asks for a verdict, and writes
the same `review.md` / `verdict` files as the primary step. It does not run Claude Code, so it has no
tool permissions or sub-agents. The responder fallback keeps the `claude-code-action` shape because
it must edit files and commit. If either fallback fails, the outcome is a tooling failure, reported
on the PR.

The token's **shape** is part of the contract, not just its presence. The public gateway accepts only
its own `dc_`-prefixed tokens and answers anything else with
`401 {"detail":"Invalid token: Not a dc_ token"}` — a value that was truncated on paste, had its
prefix stripped, or came from another environment is rejected the same way. The health gate probes
with the same credential the retry will use, so that 401 is conclusive and the gate skips with
`unauthorized-bad-token` instead of spending the request and reporting a tooling failure. When you
see that reason, the fix is the secret, not the workflow: re-set `HOUSE_GATEWAY_TOKEN` to the full
token value and re-run.

`tests/test_model_policy.py` exempts `claude-code-action` fallback steps (id ending in `-fallback`)
from the Sonnet/Opus requirement and instead asserts they use `inputs.fallback-model` with no
`--advisor`.
