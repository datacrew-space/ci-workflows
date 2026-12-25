"""Behaviour of the licence check: the standard text, the manifests, the exceptions and the lint step."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
STANDARD = (ROOT / "LICENSE").read_text(encoding="utf-8")
APACHE = "Apache License\nVersion 2.0, January 2004\n"


def run(repo: Path, name: str = "some-repo", *args: str, tooling: Path = ROOT) -> subprocess.CompletedProcess:
    script = tooling / "scripts" / "check_license.py"
    return subprocess.run(
        [sys.executable, str(script), "--root", str(repo), *args, name], capture_output=True, text=True
    )


def licensed(root: Path, text: str = STANDARD, name: str = "LICENSE") -> Path:
    (root / name).write_text(text, encoding="utf-8")
    return root


def test_the_standard_is_mit_and_names_the_organization():
    assert STANDARD.startswith("MIT License\n")
    assert re.search(r"^Copyright \(c\) \d{4} DataCrew LLC$", STANDARD, re.MULTILINE)


@pytest.mark.parametrize("year", ["2025", "2025-2026"])
def test_the_standard_passes_with_another_year(tmp_path, year):
    text = re.sub(r"\(c\) \d{4}", f"(c) {year}", STANDARD)
    assert run(licensed(tmp_path, text), "some-repo", "--public").returncode == 0


def test_line_endings_and_wrapping_do_not_matter(tmp_path):
    (tmp_path / "LICENSE").write_bytes(STANDARD.replace("\n", "\r\n").encode())
    assert run(tmp_path).returncode == 0


@pytest.mark.parametrize(
    "text",
    [
        STANDARD.replace("DataCrew LLC", "DataCrew"),
        STANDARD.replace("DataCrew LLC", "Someone Else"),
        STANDARD.replace("free of charge", "for a fee"),
        STANDARD + "\nThe software may not be used on Tuesdays.\n",
        APACHE,
        "",
    ],
    ids=["old-holder", "other-holder", "changed-text", "added-text", "apache", "empty"],
)
def test_another_licence_fails(tmp_path, text):
    result = run(licensed(tmp_path, text))
    assert result.returncode == 1
    assert "LICENSE differs" in result.stderr


def test_no_licence_fails_only_in_a_public_repository(tmp_path):
    result = run(tmp_path, "some-repo", "--public")
    assert result.returncode == 1
    assert "no LICENSE file" in result.stderr
    assert run(tmp_path).returncode == 0


@pytest.mark.parametrize(
    ("manifest", "text", "code"),
    [
        ("pyproject.toml", '[project]\nname = "x"\nlicense = "MIT"\n', 0),
        ("pyproject.toml", '[project]\nname = "x"\nlicense = { text = "MIT" }\n', 0),
        ("pyproject.toml", '[project]\nname = "x"\nlicense = { file = "LICENSE" }\n', 0),
        ("pyproject.toml", '[project]\nname = "x"\n', 0),
        ("pyproject.toml", "[tool.ruff]\nline-length = 120\n", 0),
        ("pyproject.toml", '[project]\nname = "x"\nlicense = "Apache-2.0"\n', 1),
        ("package.json", '{"license": "MIT"}', 0),
        ("package.json", "{}", 0),
        ("package.json", '{"license": "ISC"}', 1),
    ],
)
def test_a_manifest_that_names_a_licence_must_agree(tmp_path, manifest, text, code):
    licensed(tmp_path)
    (tmp_path / manifest).write_text(text, encoding="utf-8")
    result = run(tmp_path)
    assert result.returncode == code, result.stderr
    assert (manifest in result.stderr) == bool(code)


def test_a_nested_licence_is_not_checked(tmp_path):
    licensed(tmp_path)
    (tmp_path / "vendor").mkdir()
    licensed(tmp_path / "vendor", APACHE)
    assert run(tmp_path).returncode == 0


def test_an_exception_keeps_its_licence_and_no_other(tmp_path):
    kept, wrong = tmp_path / "kept", tmp_path / "wrong"
    kept.mkdir()
    wrong.mkdir()
    licensed(kept, APACHE, "LICENSE.txt")
    (kept / "pyproject.toml").write_text('[project]\nname = "x"\nlicense = "Apache-2.0"\n', encoding="utf-8")
    assert run(kept, "domolibrary", "--public").returncode == 0
    assert run(kept, "some-repo", "--public").returncode == 1
    assert run(licensed(wrong), "domolibrary", "--public").returncode == 1


@pytest.mark.parametrize(
    "entry",
    [{"license": "Apache-2.0"}, {"license": "Apache-2.0", "reason": " "}, {"license": "WTFPL", "reason": "x"}],
    ids=["no-reason", "blank-reason", "unknown-licence"],
)
def test_an_unusable_exception_stops_the_check(tmp_path, entry):
    tooling = tmp_path / "tooling"
    (tooling / "scripts").mkdir(parents=True)
    (tooling / "configs").mkdir()
    shutil.copy(ROOT / "scripts" / "check_license.py", tooling / "scripts")
    shutil.copy(ROOT / "LICENSE", tooling)
    (tooling / "configs" / "license-exceptions.json").write_text(json.dumps({"x": entry}), encoding="utf-8")
    assert run(licensed(tmp_path), tooling=tooling).returncode == 2


def lint_steps() -> list[dict]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/python-ci.yml").read_text(encoding="utf-8"))
    return workflow["jobs"]["lint"]["steps"]


def test_the_lint_job_runs_the_pinned_check_for_this_organization_only():
    names = [step.get("name") for step in lint_steps()]
    step = lint_steps()[names.index("Check the licence")]
    assert names.index("Check ruff-base.toml against the pinned upstream copy") < names.index("Check the licence")
    assert names.index("Install uv") < names.index("Check the licence")
    assert "github.repository_owner == 'datacrew-space'" in step["if"]
    assert "inputs.tooling-ref != ''" in step["if"]


@pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash script")
@pytest.mark.parametrize(("private", "code"), [("false", 1), ("true", 0), ("", 0)])
def test_the_lint_step_requires_a_licence_only_when_public(tmp_path, private, code):
    (step,) = [step for step in lint_steps() if step.get("name") == "Check the licence"]
    (tmp_path / "ci-config").symlink_to(ROOT)
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_REPOSITORY": "datacrew-space/some-repo",
        "PRIVATE": private,
    }
    result = subprocess.run(["bash", "-c", step["run"]], cwd=repo, env=env, capture_output=True, text=True)
    assert result.returncode == code, result.stderr
