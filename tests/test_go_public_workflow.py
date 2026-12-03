"""Structure of the go-public reusable workflow, its caller example and its skill."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "go-public.yml").read_text())
CALLER = yaml.safe_load((ROOT / "examples" / "go-public-caller.yml").read_text())
SKILL = (ROOT / "skills" / "go-public" / "SKILL.md").read_text()


def on_of(doc: dict) -> dict:
    return doc.get("on", doc.get(True))


def step_runs(job: dict) -> str:
    return "\n".join(s.get("run", "") for s in job["steps"])


def test_reusable_workflow_inputs_default_to_a_dry_run():
    inputs = on_of(WF)["workflow_call"]["inputs"]
    assert inputs["flip"]["default"] is False
    assert inputs["confirm"]["required"] is True


def test_workflow_accepts_only_a_manual_dispatch():
    first = WF["jobs"]["check"]["steps"][0]
    assert "workflow_dispatch" in first["if"] or "workflow_dispatch" in first["run"]


def test_flip_job_is_gated_by_flag_confirmation_and_environment():
    flip = WF["jobs"]["flip"]
    assert flip["needs"] == "check"
    assert "inputs.flip" in flip["if"]
    assert flip["environment"] == "go-public"
    assert "github.repository" in flip["if"] or "github.repository" in step_runs(flip) or "REPOSITORY" in step_runs(flip)
    assert "--accept-visibility-change-consequences" in step_runs(flip)


def test_check_job_runs_every_gate():
    runs = step_runs(WF["jobs"]["check"])
    for needle in (
        "check-private-terms.sh",
        "check-commit-identity.sh",
        "scan-secrets.sh",
        "check_public_readiness.py",
        "--tree",
        "--settings",
        "--issues",
    ):
        assert needle in runs, needle
    text = str(WF["jobs"]["check"])
    assert "--all-history" in text
    assert "--require" in text


def test_verify_job_expects_the_gated_url_to_stay_closed():
    verify = WF["jobs"]["verify"]
    assert verify["needs"] == "flip"
    runs = step_runs(verify)
    assert "401" in runs and "403" in runs


def test_no_job_uses_a_pull_request_trigger_or_a_persisted_token():
    assert "pull_request" not in on_of(WF)
    for job in WF["jobs"].values():
        for s in job["steps"]:
            if str(s.get("uses", "")).startswith("actions/checkout"):
                assert s["with"]["persist-credentials"] is False


def test_caller_is_dispatch_only_with_a_confirm_input():
    trig = on_of(CALLER)
    assert set(trig) == {"workflow_dispatch"}
    assert "confirm" in trig["workflow_dispatch"]["inputs"]
    assert "flip" in trig["workflow_dispatch"]["inputs"]


def test_skill_names_the_workflow_and_marks_the_owner_steps():
    assert SKILL.startswith("---\nname: go-public\n")
    assert "go-public.yml" in SKILL
    assert "OWNER" in SKILL and "AUTO" in SKILL
