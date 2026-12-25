"""Tests for scripts/build_primitives.py and the committed .agents/primitives.json."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_primitives.py"
spec = importlib.util.spec_from_file_location("build_primitives", SCRIPT)
bp = importlib.util.module_from_spec(spec)
sys.modules["build_primitives"] = bp
spec.loader.exec_module(bp)

KINDS = {"action", "workflow", "hook", "skill", "agent", "script"}

WORKFLOW = """name: Greet (reusable)

# A reusable workflow. Says hello to the octocat. Second sentence is not used.

on:
  workflow_call:
    inputs:
      who:
        type: string
jobs:
  hi:
    runs-on: ubuntu-latest
    steps:
      - run: echo hello
"""

ACTION = "name: Wave\ndescription: Waves at the octocat. Second sentence.\nruns:\n  using: composite\n  steps: []\n"

NOT_REUSABLE = "name: CI\n\non:\n  pull_request:\n"

HOOKS = """# Hooks for the example parent.
- id: say-hi
  name: say-hi (octocat)
  entry: scripts/hi.sh
  language: script
"""

SKILL = "---\nname: greet\ndescription: Greet the octocat. Use when hubot asks.\n---\n\n# Greet\n"
AGENT = '---\nname: greeter\ndescription: "Greets people. Read-only."\nmodel: inherit\n---\n\nBody.\n'
SCRIPT_SH = "#!/usr/bin/env bash\n# Usage: hi.sh NAME\n#\n# Print a greeting for NAME. Exits 0.\nset -eu\n"
SCRIPT_PY = '"""Count the greetings. A second sentence."""\n'


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def make_fixture(root: Path) -> Path:
    write(root, ".github/workflows/greet.yml", WORKFLOW)
    write(root, ".github/workflows/ci.yml", NOT_REUSABLE)
    write(root, "actions/wave/action.yml", ACTION)
    write(root, ".pre-commit-hooks.yaml", HOOKS)
    write(root, "skills/greet/SKILL.md", SKILL)
    write(root, ".agents/agents/greeter.md", AGENT)
    write(root, "agents/README.md", "# agents\n\nNot an agent.\n")
    write(root, "scripts/hi.sh", SCRIPT_SH)
    write(root, "scripts/count.py", SCRIPT_PY)
    write(root, "scripts/test_count.py", "")
    write(root, "scripts/_private.py", "")
    return root


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True)


def test_committed_index_is_not_stale():
    committed = (ROOT / ".agents" / "primitives.json").read_bytes().decode("utf-8")
    assert committed == bp.build(ROOT), "run: python3 -I scripts/build_primitives.py --write"


def test_check_passes_on_this_repository():
    result = run("--check")
    assert (result.returncode, result.stderr) == (0, "")


def test_every_item_has_summary_and_use_and_a_known_kind():
    data = json.loads((ROOT / ".agents" / "primitives.json").read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["items"]
    for entry in data["items"]:
        assert set(entry) == {"name", "kind", "path", "summary", "use"}
        assert entry["kind"] in KINDS
        assert entry["summary"].strip() == entry["summary"] != ""
        assert entry["use"].strip() != ""
        assert (ROOT / entry["path"]).exists()
    keys = [(e["kind"], e["name"]) for e in data["items"]]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))


def test_output_is_deterministic_and_lf_only():
    first, second = bp.build(ROOT), bp.build(ROOT)
    assert first == second
    assert "\r" not in first
    assert first.endswith("}\n")
    assert run().stdout.replace("\r\n", "\n") == first


def test_fixture_repository_produces_exactly_the_expected_items(tmp_path):
    root = make_fixture(tmp_path)
    expected = {
        "version": 1,
        "items": [
            {
                "name": "wave",
                "kind": "action",
                "path": "actions/wave/action.yml",
                "summary": "Waves at the octocat.",
                "use": "uses: <repo>/actions/wave@<sha>",
            },
            {
                "name": "greeter",
                "kind": "agent",
                "path": ".agents/agents/greeter.md",
                "summary": "Greets people.",
                "use": "layered: parent text is the base, the child adds an addendum",
            },
            {
                "name": "say-hi",
                "kind": "hook",
                "path": ".pre-commit-hooks.yaml",
                "summary": "say-hi (octocat)",
                "use": "pre-commit config entry: repo: <repo>, rev: <sha>, hooks: [{id: say-hi}]",
            },
            {
                "name": "count.py",
                "kind": "script",
                "path": "scripts/count.py",
                "summary": "Count the greetings.",
                "use": "run scripts/count.py from a checkout of the parent at the pinned commit",
            },
            {
                "name": "hi.sh",
                "kind": "script",
                "path": "scripts/hi.sh",
                "summary": "Print a greeting for NAME.",
                "use": "run scripts/hi.sh from a checkout of the parent at the pinned commit",
            },
            {
                "name": "greet",
                "kind": "skill",
                "path": "skills/greet/SKILL.md",
                "summary": "Greet the octocat.",
                "use": "read the skill; its steps run from a checkout of the parent at the pinned commit",
            },
            {
                "name": "greet",
                "kind": "workflow",
                "path": ".github/workflows/greet.yml",
                "summary": "Greet (reusable) - Says hello to the octocat.",
                "use": "uses: <repo>/.github/workflows/greet.yml@<sha>",
            },
        ],
    }
    assert json.loads(bp.build(root)) == expected


def test_crlf_sources_give_the_same_index(tmp_path):
    lf = bp.build(make_fixture(tmp_path / "lf"))
    crlf_root = make_fixture(tmp_path / "crlf")
    for path in crlf_root.rglob("*"):
        if path.is_file():
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert bp.build(crlf_root) == lf


def test_write_then_check_then_stale(tmp_path):
    root = make_fixture(tmp_path)
    assert run("--root", str(root), "--check").returncode == 1
    assert run("--root", str(root), "--write").returncode == 0
    assert run("--root", str(root), "--check").returncode == 0
    write(root, "scripts/extra.sh", "#!/bin/sh\n# Do one more thing.\n")
    stale = run("--root", str(root), "--check")
    assert stale.returncode == 1
    assert stale.stdout == ""
    assert len(stale.stderr.strip().splitlines()) == 1
    assert ".agents/primitives.json is stale" in stale.stderr


@pytest.mark.parametrize(
    ("rel", "text", "path_in_message"),
    [
        ("actions/mute/action.yml", "name: Mute\nruns:\n  using: composite\n", "actions/mute/action.yml"),
        ("scripts/silent.sh", "#!/bin/sh\nset -eu\n", "scripts/silent.sh"),
        ("scripts/usage_only.sh", "#!/bin/sh\n# Usage: usage_only.sh X\nset -eu\n", "scripts/usage_only.sh"),
        ("scripts/silent.py", "import os\n", "scripts/silent.py"),
        ("skills/bare/SKILL.md", "---\nname: bare\n---\n", "skills/bare/SKILL.md"),
        ("skills/folded/SKILL.md", "---\nname: folded\ndescription: >\n  text\n---\n", "skills/folded/SKILL.md"),
        ("agents/plain.md", "no frontmatter\n", "agents/plain.md"),
        (".github/workflows/inline.yml", "name: X\non: [workflow_call]\n", ".github/workflows/inline.yml"),
        (".github/workflows/noname.yml", "on:\n  workflow_call:\n", ".github/workflows/noname.yml"),
    ],
)
def test_a_source_without_a_summary_fails_naming_its_path(tmp_path, rel, text, path_in_message):
    root = make_fixture(tmp_path)
    write(root, rel, text)
    with pytest.raises(bp.PrimitivesError) as excinfo:
        bp.build(root)
    assert str(excinfo.value).startswith(path_in_message + ": ")
    result = run("--root", str(root))
    assert result.returncode == 2
    assert result.stdout == ""
    assert path_in_message in result.stderr


def test_hook_without_a_name_fails(tmp_path):
    root = make_fixture(tmp_path)
    write(root, ".pre-commit-hooks.yaml", "- id: nameless\n  entry: x\n")
    with pytest.raises(bp.PrimitivesError) as excinfo:
        bp.build(root)
    assert str(excinfo.value) == ".pre-commit-hooks.yaml: no summary (add a description at the top of the file)"


def test_duplicate_names_of_one_kind_fail(tmp_path):
    root = make_fixture(tmp_path)
    write(root, "agents/other.md", AGENT)
    with pytest.raises(bp.PrimitivesError) as excinfo:
        bp.build(root)
    assert str(excinfo.value) == "agents/other.md: two agent primitives are named 'greeter'"
