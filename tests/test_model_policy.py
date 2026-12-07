"""Every claude-code-action step runs Sonnet, with an Opus advisor and Haiku sub-agents (docs/model-policy.md).

Fallback steps (id ending in `-fallback`) are exempt: they request the
`inputs.fallback-model` handle (default `claude-house`) from the configured endpoint with
`--permission-mode default` and no advisor. They must still set
`CLAUDE_CODE_SUBAGENT_MODEL: haiku` and must NOT set
`CLAUDE_CODE_SUBAGENT_MODEL_FORCE`.
"""

from pathlib import Path

import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml"))


def action_steps():
    for path in WORKFLOWS:
        for job_name, job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).items():
            for s in job.get("steps", []):
                if str(s.get("uses", "")).startswith("anthropics/claude-code-action@"):
                    yield f"{path.name}:{job_name}:{s.get('name', s.get('id'))}", s


def is_fallback_step(label, step):
    """A fallback step has an id ending in '-fallback'."""
    return str(step.get("id", "")).endswith("-fallback")


def test_there_are_action_steps():
    assert len(list(action_steps())) >= 4


def test_every_action_step_pins_the_model_policy():
    for label, s in action_steps():
        if is_fallback_step(label, s):
            continue
        args = s["with"].get("claude_args", "")
        assert "--model sonnet" in args, f"{label}: missing --model sonnet"
        assert "--advisor opus" in args, f"{label}: missing --advisor opus"
        assert s.get("env", {}).get("CLAUDE_CODE_SUBAGENT_MODEL") == "haiku", f"{label}: missing CLAUDE_CODE_SUBAGENT_MODEL: haiku"
        assert "CLAUDE_CODE_SUBAGENT_MODEL_FORCE" not in s.get("env", {}), f"{label}: do not force the sub-agent model"


def test_fallback_steps_use_the_configured_fallback_model():
    """Fallback steps must use inputs.fallback-model and no advisor."""
    fallbacks = [(label, s) for label, s in action_steps() if is_fallback_step(label, s)]
    assert fallbacks, "expected at least one fallback action step"
    for label, s in fallbacks:
        args = s["with"].get("claude_args", "")
        assert "--model ${{ inputs.fallback-model }}" in args, f"{label}: fallback must use inputs.fallback-model"
        assert "--advisor" not in args, f"{label}: fallback must not have --advisor (the fallback model has no advisor tier)"
        assert s.get("env", {}).get("CLAUDE_CODE_SUBAGENT_MODEL") == "haiku", f"{label}: fallback must set CLAUDE_CODE_SUBAGENT_MODEL: haiku"
        assert "CLAUDE_CODE_SUBAGENT_MODEL_FORCE" not in s.get("env", {}), f"{label}: do not force the sub-agent model"
