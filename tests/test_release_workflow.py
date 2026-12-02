"""The reusable release workflow (release-please), its example callers and its example configs.

The workflow cannot run here, so these tests pin the parts a caller depends on: least-privilege
permissions, the action pinned by commit SHA, the outputs a gated publish job reads, the optional token
falling back to GITHUB_TOKEN, and the example configs agreeing with each other and with the callers.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
ON = WF.get("on", WF.get(True))["workflow_call"]
JOB = WF["jobs"]["release"]
STEPS = {s["name"]: s for s in JOB["steps"]}
CALLERS = {
    name: yaml.safe_load((ROOT / "examples" / name).read_text(encoding="utf-8"))
    for name in ("release-caller.yml", "release-monorepo-caller.yml")
}
CONFIGS = ROOT / "examples" / "release-please"
SHA = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+@[0-9a-f]{40}$")
OUTPUTS = {
    "releases-created",
    "paths-released",
    "releases",
    "release-created",
    "tag-name",
    "version",
    "sha",
    "html-url",
    "prs-created",
}


def test_nothing_is_granted_at_the_top_and_the_job_holds_only_what_release_please_needs():
    assert WF["permissions"] == {}
    assert JOB["permissions"] == {"contents": "write", "pull-requests": "write", "issues": "write"}
    assert JOB["timeout-minutes"] == 10
    assert JOB["runs-on"] == "${{ fromJSON(inputs.runs-on) }}"
    # Required, with no GitHub-hosted fallback: an unset CI_RUNS_ON fails the run visibly.
    assert ON["inputs"]["runs-on"]["required"] is True
    assert "default" not in ON["inputs"]["runs-on"]


def test_every_action_is_pinned_by_full_commit_sha():
    uses = [s["uses"] for s in JOB["steps"] if "uses" in s]
    assert uses, "the workflow wraps the release-please action"
    for ref in uses:
        assert SHA.match(ref), f"{ref} must be pinned by a full commit SHA"
    assert STEPS["release-please"]["uses"].startswith("googleapis/release-please-action@")


def test_the_token_is_an_optional_secret_that_falls_back_to_github_token():
    secret = ON["secrets"]["token"]
    assert secret["required"] is False
    assert STEPS["release-please"]["with"]["token"] == "${{ secrets.token || github.token }}"


BASH = shutil.which("bash")


def run_guard(event: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, "-c", JOB["steps"][0]["run"]],
        env={**os.environ, "EVENT_NAME": event},
        capture_output=True,
        text=True,
    )


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "schedule"])
def test_guard_allows_only_push_dispatch_and_schedule(event):
    assert run_guard(event).returncode == 0


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize(
    "event",
    ["pull_request", "pull_request_target", "workflow_run", "issue_comment", "pull_request_review", "release", ""],
)
def test_guard_refuses_every_other_event(event):
    result = run_guard(event)
    assert result.returncode == 1
    assert "::error::" in result.stdout


# Each job output must read the action output of the same meaning, under the action's own name.
ACTION_OUTPUT = {
    "releases-created": "releases_created",
    "paths-released": "paths_released",
    "release-created": "release_created",
    "tag-name": "tag_name",
    "version": "version",
    "sha": "sha",
    "html-url": "html_url",
    "prs-created": "prs_created",
}


@pytest.mark.parametrize("name,source", sorted(ACTION_OUTPUT.items()))
def test_each_job_output_reads_the_action_output_it_is_named_for(name, source):
    assert re.fullmatch(
        r"\$\{\{ steps\.release\.outputs\." + source + r"( \|\| '[^']*')? \}\}", JOB["outputs"][name]
    ), f"{name} must read steps.release.outputs.{source}"


def test_pull_request_events_are_refused_before_the_token_is_used():
    steps = JOB["steps"]
    guard = steps[0]
    assert guard["name"] == "Allow only push, workflow_dispatch and schedule"
    assert "${{" not in guard["run"]
    assert "exit 1" in guard["run"]
    assert steps.index(STEPS["release-please"]) > 0


def test_the_reusable_workflow_outputs_what_a_gated_job_reads():
    assert set(ON["outputs"]) == OUTPUTS
    assert set(JOB["outputs"]) == OUTPUTS
    for name, out in ON["outputs"].items():
        assert out["value"] == "${{ jobs.release.outputs." + name + " }}"
    # The gate compares against the string 'true', so an unset action output must read 'false'.
    assert JOB["outputs"]["release-created"].endswith("|| 'false' }}")
    assert JOB["outputs"]["releases-created"].endswith("|| 'false' }}")
    assert JOB["outputs"]["paths-released"].endswith("|| '[]' }}")
    assert JOB["outputs"]["releases"] == "${{ toJSON(steps.release.outputs) }}"


def test_inputs_reach_the_action_and_only_the_documented_ones_exist():
    assert set(ON["inputs"]) == {"runs-on", "config-file", "manifest-file", "target-branch"}
    with_ = STEPS["release-please"]["with"]
    assert with_["config-file"] == "${{ inputs.config-file }}"
    assert with_["manifest-file"] == "${{ inputs.manifest-file }}"
    assert with_["target-branch"] == "${{ inputs.target-branch }}"
    assert ON["inputs"]["config-file"]["default"] == "release-please-config.json"
    assert ON["inputs"]["manifest-file"]["default"] == ".release-please-manifest.json"


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_caller_calls_the_workflow_pinned_and_grants_what_it_asks_for(name):
    doc = CALLERS[name]
    on = doc.get("on", doc.get(True))
    assert "pull_request" not in on and "pull_request_target" not in on
    assert set(on["push"]["branches"]) == {"main"}
    assert doc["concurrency"]["cancel-in-progress"] is False
    call = doc["jobs"]["release"]
    assert call["uses"] == "datacrew-space/ci-workflows/.github/workflows/release.yml@<commit-sha>"
    assert call["permissions"] == JOB["permissions"]
    assert call["with"]["runs-on"] == "${{ vars.CI_RUNS_ON }}"
    assert call["secrets"] == {"token": "${{ secrets.RELEASE_PLEASE_TOKEN }}"}


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_publish_jobs_are_gated_on_the_release_outputs_and_not_on_a_tag_push(name):
    doc = CALLERS[name]
    on = doc.get("on", doc.get(True))
    assert "tags" not in on["push"]
    gated = {k: j for k, j in doc["jobs"].items() if k != "release"}
    assert gated
    for key, job in gated.items():
        assert job["needs"] == "release", key
        assert "needs.release.outputs." in job["if"], key
        assert job["permissions"] == {"contents": "read"}, key
        assert job["timeout-minutes"] == 15, key
        assert job["runs-on"] == "${{ fromJSON(vars.CI_RUNS_ON) }}", key
        for step in job["steps"]:
            if "uses" in step:
                assert SHA.match(step["uses"].split(" ")[0]), step["uses"]


def test_the_python_example_gates_on_the_root_release_and_checks_out_the_tagged_commit():
    job = CALLERS["release-caller.yml"]["jobs"]["publish"]
    assert job["if"] == "needs.release.outputs.release-created == 'true'"
    checkout = job["steps"][0]
    assert checkout["with"]["ref"] == "${{ needs.release.outputs.sha }}"
    assert checkout["with"]["persist-credentials"] is False


def test_the_monorepo_example_gates_each_package_on_its_own_path():
    job = CALLERS["release-monorepo-caller.yml"]["jobs"]["publish-api"]
    assert job["if"] == "contains(fromJSON(needs.release.outputs.paths-released), 'packages/api')"
    assert "packages/api--tag_name" in job["env"]["TAG"]


@pytest.mark.parametrize("example", sorted(p.name for p in CONFIGS.iterdir() if p.is_dir()))
def test_example_config_and_manifest_describe_the_same_packages_and_state_the_pre_one_rules(example):
    config = json.loads((CONFIGS / example / "release-please-config.json").read_text(encoding="utf-8"))
    manifest = json.loads((CONFIGS / example / ".release-please-manifest.json").read_text(encoding="utf-8"))
    assert set(config["packages"]) == set(manifest)
    for version in manifest.values():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    # Pre-1.0 behaviour is stated, not left to the defaults.
    assert config["bump-minor-pre-major"] is True
    assert config["bump-patch-for-minor-pre-major"] is False
    assert config["$schema"].endswith("/release-please/main/schemas/config.json")


def test_python_example_bumps_the_project_entry_of_uv_lock():
    config = json.loads((CONFIGS / "python-uv" / "release-please-config.json").read_text(encoding="utf-8"))
    pkg = config["packages"]["."]
    (extra,) = pkg["extra-files"]
    assert extra["type"] == "toml" and extra["path"] == "uv.lock"
    # The TOML updater parses values as tagged objects, so the filter reads `.name.value`
    # (verified against release-please 17.11.2 on a real uv.lock; see docs/release.md).
    assert extra["jsonpath"] == f"$.package[?(@.name.value=='{pkg['package-name']}')].version"
    assert config["include-component-in-tag"] is False


def test_monorepo_example_tags_one_per_package():
    config = json.loads((CONFIGS / "monorepo" / "release-please-config.json").read_text(encoding="utf-8"))
    assert config["include-component-in-tag"] is True
    assert set(config["packages"]) == {"packages/api", "packages/web"}
