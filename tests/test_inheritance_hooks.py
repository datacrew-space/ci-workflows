"""Named assertions for the inheritance hooks: the session digest and the locked-text gate (ADR 0001).

Each hook runs as a subprocess with a JSON fixture on stdin, the way Claude Code runs it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "configs" / "claude" / "hooks"
GATE = HOOKS / "inheritance_gate.py"  # replaced by the installed copy, see installed_gate
DIGEST = HOOKS / "session_digest.py"
BOOTSTRAP = ROOT / "scripts" / "bootstrap_claude_settings.py"
BASE = json.loads((ROOT / "configs" / "claude" / "settings.base.json").read_text(encoding="utf-8"))

sys.path.insert(0, str(ROOT / "scripts"))

import scaffold_lock  # noqa: E402

PARENT_TEXT = "# Reviewer\n\nBe independent.\n"
ADDENDUM = "\nLocal rule: also check the changelog.\n"


@pytest.fixture(autouse=True, scope="module")
def installed_gate(tmp_path_factory):
    """Run the gate the way users do: the copy the bootstrap installs, not the file in this checkout."""
    global GATE
    source, cfg = GATE, tmp_path_factory.mktemp("claude")
    done = subprocess.run(
        [sys.executable, str(BOOTSTRAP), "--claude-dir", str(cfg), "--apply"], capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr
    GATE = cfg / "hooks" / "inheritance_gate.py"
    yield GATE
    GATE = source


def run_hook(script: Path, stdin: str | bytes, cwd: Path | None = None) -> subprocess.CompletedProcess:
    data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
    return subprocess.run(
        [sys.executable, "-I", str(script)], input=data, capture_output=True, cwd=cwd, timeout=30, check=False
    )


def pre_tool(tool: str, **tool_input) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input})


def make_child(tmp_path: Path, with_lock: bool = True) -> Path:
    """A child repository with one locked, layered file at agents/x.md and one plain file."""
    repo = tmp_path / "child"
    (repo / ".git").mkdir(parents=True)
    (repo / "agents").mkdir()
    layered = PARENT_TEXT + scaffold_lock.marker_line("octocat/example-parent", "abc1234") + "\n" + ADDENDUM
    (repo / "agents" / "x.md").write_text(layered, encoding="utf-8")
    (repo / "notes.md").write_text("plain\n", encoding="utf-8")
    if with_lock:
        lock = {
            "version": 1,
            "parent": "octocat/example-parent",
            "commit": "abc1234",
            "files": [
                {
                    "path": "agents/x.md",
                    "parent_path": "agents/x.md",
                    "kind": "build-layered",
                    "hash": scaffold_lock.digest(PARENT_TEXT),
                }
            ],
        }
        (repo / ".scaffold.lock").write_text(json.dumps(lock), encoding="utf-8")
    return repo


def decision(result: subprocess.CompletedProcess) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["hookSpecificOutput"]


def assert_silent(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"" and result.stderr == b""


def test_edit_above_the_marker_asks_and_names_both_ways_out(tmp_path):
    repo = make_child(tmp_path)
    target = repo / "agents" / "x.md"
    out = decision(run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="independent", new_string="lax")))
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "ask"
    reason = out["permissionDecisionReason"]
    assert "agents/x.md" in reason and "octocat/example-parent" in reason
    assert "move the change below the marker" in reason and "promote it to the parent" in reason
    assert "this repo and its children" in reason and "every child" in reason


def test_edit_below_the_marker_is_silent(tmp_path):
    target = make_child(tmp_path) / "agents" / "x.md"
    result = run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="changelog", new_string="docs"))
    assert_silent(result)


def test_write_changing_parent_text_asks_and_write_keeping_it_is_silent(tmp_path):
    target = make_child(tmp_path) / "agents" / "x.md"
    current = target.read_text(encoding="utf-8")
    changed = current.replace("independent", "lax")
    assert (
        decision(run_hook(GATE, pre_tool("Write", file_path=str(target), content=changed)))["permissionDecision"]
        == "ask"
    )
    kept = current.replace("changelog", "docs")
    assert_silent(run_hook(GATE, pre_tool("Write", file_path=str(target), content=kept)))


def test_write_that_drops_the_marker_asks(tmp_path):
    target = make_child(tmp_path) / "agents" / "x.md"
    result = run_hook(GATE, pre_tool("Write", file_path=str(target), content=PARENT_TEXT))
    assert decision(result)["permissionDecision"] == "ask"


def test_edit_that_does_not_match_is_silent(tmp_path):
    target = make_child(tmp_path) / "agents" / "x.md"
    result = run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="not in the file", new_string="x"))
    assert_silent(result)


def test_file_outside_the_lock_is_silent(tmp_path):
    target = make_child(tmp_path) / "notes.md"
    assert_silent(run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="plain", new_string="fancy")))


def test_repository_without_a_lock_is_silent(tmp_path):
    target = make_child(tmp_path, with_lock=False) / "agents" / "x.md"
    result = run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="independent", new_string="lax"))
    assert_silent(result)


def test_unreadable_lock_is_silent(tmp_path):
    repo = make_child(tmp_path)
    (repo / ".scaffold.lock").write_text("{not json", encoding="utf-8")
    target = repo / "agents" / "x.md"
    assert_silent(run_hook(GATE, pre_tool("Edit", file_path=str(target), old_string="independent", new_string="lax")))


@pytest.mark.parametrize(
    "stdin",
    [
        "",
        "not json",
        "[]",
        "{}",
        json.dumps({"tool_name": "Edit"}),
        json.dumps({"tool_name": "Edit", "tool_input": {"file_path": 5}}),
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
        b"\xff\xfe\x00",
    ],
)
def test_malformed_input_is_silent(stdin):
    assert_silent(run_hook(GATE, stdin))


def test_new_file_gets_a_note_when_find_upstream_exists(tmp_path):
    repo = make_child(tmp_path)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "find_upstream.py").write_text("print('x')\n", encoding="utf-8")
    new_file = repo / "src" / "deep" / "new.py"
    result = run_hook(GATE, pre_tool("Write", file_path=str(new_file), content="x = 1\n"))
    out = decision(result)
    assert out["hookEventName"] == "PreToolUse" and "permissionDecision" not in out
    assert "python3 -I scripts/find_upstream.py <topic>" in out["additionalContext"]
    assert "\n" not in out["additionalContext"]


def test_new_file_is_silent_without_find_upstream_or_outside_a_repository(tmp_path):
    repo = make_child(tmp_path)
    assert_silent(run_hook(GATE, pre_tool("Write", file_path=str(repo / "new.py"), content="x = 1\n")))
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert_silent(run_hook(GATE, pre_tool("Write", file_path=str(outside / "new.py"), content="x = 1\n")))


def test_overwriting_an_existing_plain_file_is_silent(tmp_path):
    repo = make_child(tmp_path)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "find_upstream.py").write_text("print('x')\n", encoding="utf-8")
    assert_silent(run_hook(GATE, pre_tool("Write", file_path=str(repo / "notes.md"), content="new\n")))


def digest_repo(tmp_path: Path, body: str | None) -> Path:
    repo = tmp_path / "session"
    (repo / "scripts").mkdir(parents=True)
    if body is not None:
        (repo / "scripts" / "find_upstream.py").write_text(body, encoding="utf-8")
    return repo


def test_digest_is_silent_when_find_upstream_is_missing(tmp_path):
    repo = digest_repo(tmp_path, None)
    assert_silent(run_hook(DIGEST, json.dumps({"hook_event_name": "SessionStart", "cwd": str(repo)})))
    assert_silent(run_hook(DIGEST, "", cwd=repo))
    assert_silent(run_hook(DIGEST, "not json", cwd=repo))


def test_digest_is_silent_when_find_upstream_fails_or_prints_nothing(tmp_path):
    failing = digest_repo(tmp_path, "import sys\nprint('half a digest')\nsys.exit(1)\n")
    assert_silent(run_hook(DIGEST, json.dumps({"cwd": str(failing)})))
    empty = tmp_path / "empty"
    (empty / "scripts").mkdir(parents=True)
    (empty / "scripts" / "find_upstream.py").write_text("pass\n", encoding="utf-8")
    assert_silent(run_hook(DIGEST, json.dumps({"cwd": str(empty)})))


def test_digest_prints_the_digest_as_additional_context(tmp_path):
    body = "import sys\nassert sys.argv[1:] == ['--hook-digest'], sys.argv\nprint('Parent: octocat/example-parent')\n"
    repo = digest_repo(tmp_path, body)
    out = decision(run_hook(DIGEST, json.dumps({"hook_event_name": "SessionStart", "cwd": str(repo)})))
    assert out == {"hookEventName": "SessionStart", "additionalContext": "Parent: octocat/example-parent"}


def hook_commands(event: str) -> list[str]:
    return [h["command"] for group in BASE["hooks"][event] for h in group["hooks"]]


def test_base_wires_both_hooks_with_the_documented_matchers():
    start = [g for g in BASE["hooks"]["SessionStart"] if "session_digest.py" in g["hooks"][0]["command"]]
    assert [g["matcher"] for g in start] == ["startup|resume|clear|compact"]
    pre = BASE["hooks"]["PreToolUse"]
    assert [g["matcher"] for g in pre] == ["Write|Edit"] and "inheritance_gate.py" in pre[0]["hooks"][0]["command"]
    for command in [*hook_commands("PreToolUse"), start[0]["hooks"][0]["command"]]:
        assert "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/" in command


def test_bootstrap_installs_the_hooks_and_is_idempotent(tmp_path):
    def apply() -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(BOOTSTRAP), "--claude-dir", str(tmp_path), "--apply"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    first = apply()
    assert first.returncode == 0, first.stderr
    for name in ("session_digest.py", "inheritance_gate.py"):
        assert (tmp_path / "hooks" / name).read_bytes() == (HOOKS / name).read_bytes()
    assert (tmp_path / "hooks" / "scaffold_lock.py").read_bytes() == (
        ROOT / "scripts" / "scaffold_lock.py"
    ).read_bytes()
    settings = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert settings["hooks"]["PreToolUse"] == BASE["hooks"]["PreToolUse"]
    assert settings["hooks"]["SessionStart"] == BASE["hooks"]["SessionStart"]
    backups = sorted(tmp_path.glob("settings.json.*"))
    second = apply()
    assert second.returncode == 0 and "No changes" in second.stdout
    assert sorted(tmp_path.glob("settings.json.*")) == backups
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8")) == settings


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is needed to run the hook commands")
def test_installed_hook_commands_run_under_bash_and_stay_silent_on_empty_input(tmp_path):
    cfg = tmp_path / "cfg"
    done = subprocess.run(
        [sys.executable, str(BOOTSTRAP), "--claude-dir", str(cfg), "--apply"], capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(cfg)}
    for command in [*hook_commands("PreToolUse"), hook_commands("SessionStart")[1]]:
        result = subprocess.run(
            ["bash", "-c", command], input=b"", capture_output=True, env=env, cwd=tmp_path, check=False
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == b""


def test_installed_gate_asks_in_a_child_that_has_no_scaffold_lock_script(tmp_path):
    """The gate runs from <claude-dir>/hooks, not from this checkout, and the child ships no scaffold_lock.py."""
    cfg = tmp_path / "cfg"
    done = subprocess.run(
        [sys.executable, str(BOOTSTRAP), "--claude-dir", str(cfg), "--apply"], capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr
    repo = make_child(tmp_path)
    assert not (repo / "scripts").exists()
    target = repo / "agents" / "x.md"
    installed = cfg / "hooks" / "inheritance_gate.py"
    out = decision(
        run_hook(installed, pre_tool("Edit", file_path=str(target), old_string="independent", new_string="lax"))
    )
    assert out["permissionDecision"] == "ask"
    assert_silent(
        run_hook(installed, pre_tool("Edit", file_path=str(target), old_string="changelog", new_string="docs"))
    )
