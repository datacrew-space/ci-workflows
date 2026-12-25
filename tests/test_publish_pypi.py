"""The PyPI layer: python-package.yml, actions/publish-pypi and the caller every repository copies.

PyPI does not accept a reusable workflow as a trusted publisher, so the caller holds the upload job. These
tests keep that job, its permission and its gates where they have to be.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / ".github" / "workflows" / "python-package.yml"
ACTION = ROOT / "actions" / "publish-pypi" / "action.yml"
CALLER = ROOT / "examples" / "publish-pypi-caller.yml"


def load(path: Path) -> dict:
    # BaseLoader keeps `on:` a string and every value as written.
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_only_the_callers_upload_job_can_ask_for_an_identity_token():
    caller = load(CALLER)
    assert caller["permissions"] == {}
    holders = [name for name, job in caller["jobs"].items() if "id-token" in job["permissions"]]
    assert holders == ["publish"]
    assert caller["jobs"]["publish"]["permissions"] == {"id-token": "write"}
    build = load(BUILD)
    assert build["permissions"] == {}
    assert build["jobs"]["build"]["permissions"] == {"contents": "read", "checks": "read"}


def test_the_upload_job_lives_in_the_caller_and_has_only_the_shared_action():
    job = load(CALLER)["jobs"]["publish"]
    assert "uses" not in job, "a reusable workflow cannot be a PyPI publisher"
    assert [step["uses"] for step in job["steps"]] == ["datacrew-space/ci-workflows/actions/publish-pypi@<COMMIT_SHA>"]
    assert job["environment"]["name"] == "pypi"
    assert job["if"] == "needs.build.outputs.publish == 'true'"


def test_the_repository_variable_switches_every_job_off():
    jobs = load(CALLER)["jobs"]
    assert jobs["runner"]["if"] == "vars.PYPI_PUBLISH_ENABLED == 'true'"
    # A skipped job skips the jobs that need it, unless their own `if:` calls a status function.
    assert jobs["build"]["needs"] == "runner"
    assert "if" not in jobs["build"]
    assert jobs["publish"]["needs"] == ["runner", "build"]
    assert not re.search(r"always|failure|cancelled", jobs["publish"]["if"])


def test_the_caller_starts_on_a_release_or_by_hand_only():
    caller = load(CALLER)
    assert caller["on"] == {"release": {"types": ["published"]}, "workflow_dispatch": ""}
    assert caller["concurrency"]["cancel-in-progress"] == "false"


def test_the_caller_names_no_package():
    values = CALLER.read_text(encoding="utf-8")
    inputs = load(CALLER)["jobs"]["build"]["with"]
    assert set(inputs) == {"tooling-ref", "runs-on"}
    assert set(re.findall(r"@(\S+)", values)) == {"<COMMIT_SHA>"}


def test_publish_is_true_only_on_a_tag_and_the_action_checks_again():
    outputs = load(BUILD)["jobs"]["build"]["outputs"]
    assert outputs["publish"] == "${{ github.ref_type == 'tag' && 'true' || 'false' }}"
    first = load(ACTION)["runs"]["steps"][0]
    assert '"$GITHUB_REF_TYPE" != "tag"' in first["run"]
    assert "exit 1" in first["run"]


def test_a_tag_needs_the_required_check_before_the_build():
    names = [step["name"] for step in load(BUILD)["jobs"]["build"]["steps"]]
    green = names.index("Require the check to be green on the tagged commit")
    assert green < names.index("Build the sdist and the wheel") < names.index("Check the built files")
    assert names.index("Check the built files") < names.index("Upload the files for the publish job")


def test_the_upload_uses_trusted_publishing_and_can_be_repeated():
    upload = load(ACTION)["runs"]["steps"][-1]["run"]
    assert "uv publish" in upload
    assert "--trusted-publishing always" in upload
    assert "--check-url https://pypi.org/simple/" in upload


def test_no_expression_is_expanded_inside_a_shell_script():
    steps = [*load(BUILD)["jobs"]["build"]["steps"], *load(ACTION)["runs"]["steps"]]
    assert [s["name"] for s in steps if "${{" in s.get("run", "")] == []


def test_every_action_is_pinned_by_commit():
    for path in (BUILD, ACTION):
        for ref in re.findall(r"uses:\s*\S+@(\S+)", path.read_text(encoding="utf-8")):
            assert re.fullmatch(r"[0-9a-f]{40}", ref), f"{path.name}: {ref}"


def test_the_two_files_install_the_same_uv():
    assert (
        load(BUILD)["on"]["workflow_call"]["inputs"]["uv-version"]["default"]
        == (load(ACTION)["inputs"]["uv-version"]["default"])
    )
