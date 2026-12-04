"""Every claude-code-action step runs Sonnet, with an Opus advisor and Haiku sub-agents (docs/model-policy.md)."""

from pathlib import Path

import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml"))


def action_steps():
    for path in WORKFLOWS:
        for job_name, job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).items():
            for s in job.get("steps", []):
                if str(s.get("uses", "")).startswith("anthropics/claude-code-action@"):
                    yield f"{path.name}:{job_name}:{s.get('name', s.get('id'))}", s


def test_there_are_action_steps():
    assert len(list(action_steps())) >= 4


def test_every_action_step_pins_the_model_policy():
    for label, s in action_steps():
        args = s["with"].get("claude_args", "")
        assert "--model sonnet" in args, f"{label}: missing --model sonnet"
        assert "--advisor opus" in args, f"{label}: missing --advisor opus"
        assert s.get("env", {}).get("CLAUDE_CODE_SUBAGENT_MODEL") == "haiku", f"{label}: missing CLAUDE_CODE_SUBAGENT_MODEL: haiku"
        assert "CLAUDE_CODE_SUBAGENT_MODEL_FORCE" not in s.get("env", {}), f"{label}: do not force the sub-agent model"
