"""Tests for scripts/scaffold_lock.py (ADR 0001)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "scaffold_lock.py"
spec = importlib.util.spec_from_file_location("scaffold_lock", SCRIPT)
sl = importlib.util.module_from_spec(spec)
sys.modules["scaffold_lock"] = sl
spec.loader.exec_module(sl)

PARENT = "owner/parent"
SHA = "a" * 40
PARENT_TEXT = "---\nname: x\nmodel: inherit\n---\n\nBody.\n"


def make_child(tmp_path: Path, child_text: str | None = None, lock_hash: str | None = None) -> Path:
    marker = sl.marker_line(PARENT, SHA)
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "x.md").write_text(
        child_text if child_text is not None else PARENT_TEXT + marker + "\n", encoding="utf-8", newline=""
    )
    lock = {
        "version": 1, "parent": PARENT, "commit": SHA,
        "files": [{"path": "agents/x.md", "parent_path": "agents/x.md", "kind": "build-layered",
                   "hash": lock_hash or sl.digest(PARENT_TEXT)}],
    }
    (tmp_path / ".scaffold.lock").write_text(json.dumps(lock), encoding="utf-8")
    return tmp_path


def run(root: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "check", "--root", str(root), *extra],
                          capture_output=True, text=True)


def test_marker_has_no_frontmatter_fence():
    assert "---" not in sl.marker_line(PARENT, SHA)


def test_unchanged_file_passes(tmp_path):
    assert run(make_child(tmp_path)).returncode == 0


def test_no_lock_means_not_enrolled(tmp_path):
    assert run(tmp_path).returncode == 0


def test_edit_above_marker_fails_and_names_both_fixes(tmp_path):
    root = make_child(tmp_path, PARENT_TEXT.replace("inherit", "opus") + sl.marker_line(PARENT, SHA) + "\n")
    r = run(root)
    assert r.returncode == 1
    assert "below the marker" in r.stderr and "promote" in r.stderr


def test_edit_below_marker_passes(tmp_path):
    root = make_child(tmp_path, PARENT_TEXT + sl.marker_line(PARENT, SHA) + "\n\nLocal note.\n")
    assert run(root).returncode == 0


def test_crlf_copy_passes(tmp_path):
    text = (PARENT_TEXT + sl.marker_line(PARENT, SHA) + "\n").replace("\n", "\r\n")
    assert run(make_child(tmp_path, text)).returncode == 0


def test_missing_marker_fails(tmp_path):
    r = run(make_child(tmp_path, PARENT_TEXT))
    assert r.returncode == 1 and "no scaffold-lock marker" in r.stderr


def test_marker_commit_must_match_lock(tmp_path):
    root = make_child(tmp_path, PARENT_TEXT + sl.marker_line(PARENT, "b" * 40) + "\n")
    r = run(root)
    assert r.returncode == 1 and "Move both together" in r.stderr


def test_listed_file_missing_fails(tmp_path):
    root = make_child(tmp_path)
    (root / "agents" / "x.md").unlink()
    r = run(root)
    assert r.returncode == 1 and "missing" in r.stderr


def test_other_kinds_are_not_checked(tmp_path):
    root = make_child(tmp_path)
    lock = json.loads((root / ".scaffold.lock").read_text())
    lock["files"][0]["kind"] = "seeded"
    (root / ".scaffold.lock").write_text(json.dumps(lock))
    (root / "agents" / "x.md").write_text("anything\n")
    assert run(root).returncode == 0


def test_bad_lock_is_a_config_error(tmp_path):
    (tmp_path / ".scaffold.lock").write_text("{not json")
    assert run(tmp_path).returncode == 2


def git_parent(tmp_path: Path, sha_matches: bool = True) -> Path:
    parent = tmp_path / "parent"
    (parent / "agents").mkdir(parents=True)
    (parent / "agents" / "x.md").write_text(PARENT_TEXT, encoding="utf-8")
    git = ["git", "-C", str(parent), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    return parent


def pin_to_head(root: Path, parent: Path) -> None:
    head = subprocess.run(["git", "-C", str(parent), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    lock = json.loads((root / ".scaffold.lock").read_text())
    lock["commit"] = head
    (root / ".scaffold.lock").write_text(json.dumps(lock))
    f = root / "agents" / "x.md"
    f.write_text(f.read_text().replace(SHA, head), newline="")


def test_verify_parent_passes_when_hash_and_pin_match(tmp_path):
    parent = git_parent(tmp_path)
    child = tmp_path / "child"
    child.mkdir()
    root = make_child(child)
    pin_to_head(root, parent)
    assert run(root, "--verify-parent", str(parent)).returncode == 0


def test_verify_parent_fails_closed_when_dir_is_not_a_git_checkout(tmp_path):
    parent = tmp_path / "parent"
    (parent / "agents").mkdir(parents=True)
    (parent / "agents" / "x.md").write_text(PARENT_TEXT, encoding="utf-8")
    child = tmp_path / "child"
    child.mkdir()
    r = run(make_child(child), "--verify-parent", str(parent))
    assert r.returncode == 2 and "cannot read the commit" in r.stderr


def test_verify_parent_fails_when_checkout_is_at_another_commit(tmp_path):
    parent = git_parent(tmp_path)
    child = tmp_path / "child"
    child.mkdir()
    r = run(make_child(child), "--verify-parent", str(parent))  # lock pins SHA ("aaaa..."), checkout is elsewhere
    assert r.returncode == 1 and "lock pins" in r.stderr


def test_verify_parent_fails_when_parent_file_is_missing(tmp_path):
    parent = git_parent(tmp_path)
    child = tmp_path / "child"
    child.mkdir()
    root = make_child(child)
    pin_to_head(root, parent)
    lock = json.loads((root / ".scaffold.lock").read_text())
    lock["files"][0]["parent_path"] = "agents/gone.md"
    (root / ".scaffold.lock").write_text(json.dumps(lock))
    r = run(root, "--verify-parent", str(parent))
    assert r.returncode == 1 and "does not exist in the parent" in r.stderr


def test_malformed_lock_shapes_exit_2(tmp_path):
    for bad in (
        {"version": 1, "parent": "p", "commit": "c", "files": "nope"},
        {"version": 1, "parent": 3, "commit": "c", "files": []},
        {"version": 1, "parent": "p", "commit": "c", "files": [{"path": "../x", "parent_path": "x", "kind": "seeded", "hash": "h"}]},
        {"version": 1, "parent": "p", "commit": "c", "files": [{"path": "/etc/x", "parent_path": "x", "kind": "seeded", "hash": "h"}]},
    ):
        (tmp_path / ".scaffold.lock").write_text(json.dumps(bad))
        assert run(tmp_path).returncode == 2, bad


def test_verify_parent_catches_a_forged_lock_hash(tmp_path):
    # The child edits the text above the marker AND the hash in the lock: offline check passes,
    # recomputing from the parent does not.
    edited = PARENT_TEXT.replace("inherit", "opus")
    child = tmp_path / "child"
    child.mkdir()
    root = make_child(child, edited + sl.marker_line(PARENT, SHA) + "\n", lock_hash=sl.digest(edited))
    assert run(root).returncode == 0
    parent = git_parent(tmp_path)
    pin_to_head(root, parent)
    r = run(root, "--verify-parent", str(parent))
    assert r.returncode == 1 and "does not match" in r.stderr
