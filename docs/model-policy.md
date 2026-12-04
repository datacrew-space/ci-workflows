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
