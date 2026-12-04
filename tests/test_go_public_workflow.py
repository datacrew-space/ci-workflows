"""Structure of the go-public reusable workflow, its caller example and its skill."""

import re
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
    assert (
        "github.repository" in flip["if"] or "github.repository" in step_runs(flip) or "REPOSITORY" in step_runs(flip)
    )
    assert "--accept-visibility-change-consequences" in step_runs(flip)


def test_check_job_runs_every_gate():
    runs = step_runs(WF["jobs"]["check"])
    for needle in (
        "check-private-terms.sh",
        "check-commit-identity.sh",
        "scan-history-secrets.sh",
        "check_public_readiness.py",
        "--tree",
        "--settings",
        "--environment",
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


def secret_refs(node) -> set[str]:
    return set(re.findall(r"secrets\.([A-Z_]+)", str(node)))


def test_the_admin_token_reaches_only_the_flip_job_through_the_environment():
    secrets = on_of(WF)["workflow_call"]["secrets"]
    assert "GO_PUBLIC_TOKEN" not in secrets, "an environment secret is not passed by the caller"
    assert "GO_PUBLIC_READ_TOKEN" in secrets and secrets["GO_PUBLIC_READ_TOKEN"]["required"] is False
    for name in ("check", "verify"):
        assert "GO_PUBLIC_TOKEN" not in secret_refs(WF["jobs"][name]), name
    assert "GO_PUBLIC_TOKEN" in secret_refs(WF["jobs"]["flip"])
    assert WF["jobs"]["flip"]["environment"] == "go-public"
    assert "GO_PUBLIC_TOKEN" not in secret_refs(CALLER)
    assert "GO_PUBLIC_TOKEN" not in secret_refs(WF["jobs"]["check"]["steps"])


def test_check_reads_settings_with_the_read_token_and_falls_back_to_the_job_token():
    text = str(WF["jobs"]["check"])
    assert "GO_PUBLIC_READ_TOKEN || github.token" in text


def test_check_fetches_pull_request_refs_before_the_history_scans():
    names = [s.get("name", "") for s in WF["jobs"]["check"]["steps"]]
    fetch = next(i for i, n in enumerate(names) if "pull request refs" in n.lower())
    for scan in ("Token shapes in every commit", "Private terms in every commit", "Commit identity in every commit"):
        assert fetch < names.index(scan), scan
    assert "refs/pull/" in WF["jobs"]["check"]["steps"][fetch]["run"]


def test_the_flip_refuses_when_the_repository_changed_since_the_check():
    assert "fingerprint" in WF["jobs"]["check"]["outputs"]
    flip = str(WF["jobs"]["flip"])
    assert "--fingerprint" in flip and "needs.check.outputs.fingerprint" in flip


def test_secret_scanning_is_enabled_by_the_flip_job_which_holds_the_token():
    assert "secret_scanning" in step_runs(WF["jobs"]["flip"])
    assert "secret_scanning" not in step_runs(WF["jobs"]["verify"])


def test_verify_does_not_read_a_rate_limit_as_private():
    runs = step_runs(WF["jobs"]["verify"])
    assert "429" in runs and "visibility" in runs


def test_caller_pins_the_reusable_workflow_and_exposes_runs_on():
    text = (ROOT / "examples" / "go-public-caller.yml").read_text()
    assert "@main" not in text and "tooling-ref: main" not in text
    assert "runs-on" in CALLER["jobs"]["go-public"]["with"]
    assert "runs-on" in on_of(CALLER)["workflow_dispatch"]["inputs"]


def test_skill_documents_the_environment_secret_and_the_gaps():
    needles = (
        "environment secret",
        "GO_PUBLIC_READ_TOKEN",
        "refs/pull",
        "reachable only by SHA",
        "edit history",
        "billing",
    )
    for needle in needles:
        assert needle in SKILL, needle


def lines_of(step: dict) -> list[str]:
    return step.get("run", "").splitlines()


def test_flip_job_never_checks_out_or_runs_code_inside_the_repository_under_test():
    flip = WF["jobs"]["flip"]
    for step in flip["steps"]:
        assert not str(step.get("uses", "")).startswith("actions/checkout"), "no checkout in the flip job"
        if step.get("run"):
            wd = str(step.get("working-directory", ""))
            assert "runner.temp" in wd or "RUNNER_TEMP" in wd, step.get("name")
    for needle in ("GITHUB_WORKSPACE", "github.workspace"):
        assert needle not in str(flip), needle


def test_flip_job_clones_only_to_the_runner_temp_directory():
    flip = WF["jobs"]["flip"]
    runs = step_runs(flip)
    assert "git clone" in runs and "--bare" in runs
    assert "--git-dir" in runs or "git -C" in runs
    assert "$RUNNER_TEMP" in runs


def test_every_python_and_pip_invocation_is_isolated():
    for name, job in WF["jobs"].items():
        for step in job["steps"]:
            for line in lines_of(step):
                for m in re.finditer(r"(?<![\w/.-])python3?\s+(\S+)", line):
                    assert m.group(1) == "-I", (name, line)
                if "pip install" in line:
                    assert "python -I -m pip install" in line, (name, line)


def test_pip_installs_run_outside_the_workspace_in_every_job():
    for name, job in WF["jobs"].items():
        for step in job["steps"]:
            if "pip install" in step.get("run", ""):
                assert "runner.temp" in str(step.get("working-directory", "")), (name, step["name"])


def test_git_auth_header_is_passed_through_the_environment_not_argv():
    for name in ("check", "flip"):
        for step in WF["jobs"][name]["steps"]:
            run = step.get("run", "")
            if "extraheader" in run or "GIT_CONFIG" in run:
                assert "git -c" not in run, (name, step["name"])
                assert "GIT_CONFIG_COUNT" in run and "GIT_CONFIG_VALUE_0" in run
                assert "::add-mask::" in run


def test_verify_runs_after_a_failed_flip_unless_the_flip_was_skipped():
    verify = WF["jobs"]["verify"]
    assert "always()" in verify["if"]
    assert "needs.flip.result != 'skipped'" in verify["if"]


def test_actionlint_ignores_only_the_undeclared_environment_secret_in_this_file():
    cfg = yaml.safe_load((ROOT / ".github" / "actionlint.yaml").read_text())
    assert list(cfg["paths"]) == [".github/workflows/go-public.yml"]
    patterns = cfg["paths"][".github/workflows/go-public.yml"]["ignore"]
    assert len(patterns) == 1 and "go_public_token" in patterns[0]
