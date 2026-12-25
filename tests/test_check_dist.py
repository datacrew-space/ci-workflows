"""scripts/check_dist.py: what may be uploaded to PyPI."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_dist.py"


def metadata(name: str, version: str, requires: tuple[str, ...] = ()) -> bytes:
    lines = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    lines += [f"Requires-Dist: {r}" for r in requires]
    return ("\n".join(lines) + "\n\nThe body mentions Name: other @ https://example.com\n").encode()


def wheel(dist: Path, name="octo-greeter", version="1.2.3", requires=(), tag="py3-none-any") -> None:
    stem = f"{name.replace('-', '_')}-{version}"
    with zipfile.ZipFile(dist / f"{stem}-{tag}.whl", "w") as archive:
        archive.writestr(f"{stem}.dist-info/METADATA", metadata(name, version, requires))


def sdist(dist: Path, name="octo-greeter", version="1.2.3", requires=()) -> None:
    stem = f"{name.replace('-', '_')}-{version}"
    with tarfile.open(dist / f"{stem}.tar.gz", "w:gz") as archive:
        # The egg-info copy sits deeper and must not be taken for the package's own metadata.
        for path in (f"{stem}/PKG-INFO", f"{stem}/src/x.egg-info/PKG-INFO"):
            body = metadata(name, version, requires)
            info = tarfile.TarInfo(path)
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))


def run(dist: Path, *args: str, output: Path | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}
    if output:
        env["GITHUB_OUTPUT"] = str(output)
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(dist), *args], capture_output=True, text=True, env=env
    )


def test_a_matching_tag_passes_and_writes_the_outputs(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel(dist)
    sdist(dist)
    output = tmp_path / "out"
    result = run(dist, "--tag=v1.2.3", output=output)
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.read_text(encoding="utf-8") == "name=octo-greeter\nversion=1.2.3\n"


def test_without_a_tag_the_files_are_still_checked(tmp_path):
    wheel(tmp_path)
    sdist(tmp_path)
    assert run(tmp_path).stdout == "name=octo-greeter\nversion=1.2.3\n"


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2.4", "v1.2.3.0", "", "v1.2.3\nname=evil"])
def test_any_other_tag_fails(tmp_path, tag):
    wheel(tmp_path)
    sdist(tmp_path)
    result = run(tmp_path, f"--tag={tag}")
    assert result.returncode == 1
    assert "does not match the built version" in result.stdout


def test_wheel_and_sdist_must_agree(tmp_path):
    wheel(tmp_path)
    sdist(tmp_path, version="1.2.4")
    result = run(tmp_path)
    assert result.returncode == 1
    assert "disagree" in result.stdout


def test_two_spellings_of_one_name_agree(tmp_path):
    wheel(tmp_path, name="Octo_Greeter")
    sdist(tmp_path)
    assert run(tmp_path).returncode == 0


@pytest.mark.parametrize("missing", ["wheel", "sdist"])
def test_both_kinds_are_required(tmp_path, missing):
    (sdist if missing == "wheel" else wheel)(tmp_path)
    assert run(tmp_path).returncode == 1


def test_an_empty_directory_fails(tmp_path):
    assert run(tmp_path).returncode == 1


@pytest.mark.parametrize(
    "requirement",
    [
        "helper @ git+https://example.com/helper.git@abc",
        "helper[extra]@https://example.com/h.whl ; python_version > '3'",
    ],
)
def test_a_direct_url_dependency_fails_and_is_named(tmp_path, requirement):
    wheel(tmp_path, requires=("requests>=2", requirement))
    sdist(tmp_path)
    result = run(tmp_path)
    assert result.returncode == 1
    assert "'helper'" in result.stdout


def test_ordinary_dependencies_pass(tmp_path):
    requires = ("requests>=2,<3", "tool[cli]>=1; extra == 'x' and platform_version != '@'")
    wheel(tmp_path, requires=requires)
    sdist(tmp_path, requires=requires)
    assert run(tmp_path).returncode == 0


def test_a_damaged_file_is_reported_as_unreadable(tmp_path):
    wheel(tmp_path)
    (tmp_path / "octo_greeter-1.2.3.tar.gz").write_bytes(b"not an archive")
    result = run(tmp_path)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
