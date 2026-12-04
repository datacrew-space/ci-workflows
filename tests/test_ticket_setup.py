"""Ticket setup: the label script, the docs script, the templates and the skill wiring."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "set-up-tickets"
TEMPLATES = SKILL / "templates"
LABELS_SH = ROOT / "scripts" / "ensure-triage-labels.sh"
DOCS_SH = ROOT / "scripts" / "add-ticket-docs.sh"
TRIAGE_LABELS = ("needs-triage", "needs-info", "ready-for-agent", "ready-for-human", "wontfix")
GUIDES = ("issue-tracker.md", "triage-labels.md", "domain.md")
SH = shutil.which("sh")
needs_sh = pytest.mark.skipif(SH is None, reason="no POSIX sh on PATH")

FAKE_GH = """#!/bin/sh
# Fake gh: labels live one per line in $FAKE_GH_STATE; $FAKE_GH_DENY makes every call fail.
[ -n "${FAKE_GH_DENY:-}" ] && { echo "HTTP 403: no access" >&2; exit 1; }
echo "$@" >> "$FAKE_GH_STATE.calls"
case "$1 $2" in
  "label list") cat "$FAKE_GH_STATE" ;;
  "label create") echo "$3" >> "$FAKE_GH_STATE" ;;
  *) exit 9 ;;
esac
"""


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_templates_credit_upstream_and_match_the_label_script():
    for name in GUIDES:
        assert "mattpocock/skills" in read(TEMPLATES / name)
    table, script = read(TEMPLATES / "triage-labels.md"), read(LABELS_SH)
    for label in TRIAGE_LABELS:
        assert f"`{label}`" in table
        assert re.search(rf"^{label}\|", script, re.MULTILINE)


def test_agents_block_links_resolve_to_the_guides():
    block = read(TEMPLATES / "agents-block.md")
    assert block.startswith("## Agent skills")
    assert set(re.findall(r"`(docs/agents/[\w.-]+)`", block)) == {f"docs/agents/{g}" for g in GUIDES}


def test_skill_names_upstream_and_both_scripts():
    text = read(SKILL / "SKILL.md")
    assert text.startswith("---\nname: set-up-tickets\n")
    assert "mattpocock/skills" in text
    assert "scripts/ensure-triage-labels.sh" in text and "scripts/add-ticket-docs.sh" in text


def test_skill_is_reachable_from_ci_flows_agents_and_readme():
    assert "set-up-tickets/SKILL.md" in read(ROOT / "skills" / "set-up-ci-flows" / "SKILL.md")
    assert "skills/set-up-tickets/" in read(ROOT / "AGENTS.md")
    assert "skills/set-up-tickets/SKILL.md" in read(ROOT / "README.md")


def test_ci_flows_is_the_single_list_of_what_a_repo_adopts():
    assert "single list of what a repository adopts" in read(ROOT / "skills" / "set-up-ci-flows" / "SKILL.md")


def test_triage_doc_names_the_script_instead_of_saying_labels_may_not_exist():
    text = read(ROOT / "docs" / "agents" / "triage-labels.md")
    assert "scripts/ensure-triage-labels.sh" in text
    assert "documented here only" not in text


@pytest.mark.skipif(os.name == "nt", reason="git file modes are not reliable on Windows")
def test_scripts_are_executable():
    for p in (LABELS_SH, DOCS_SH):
        assert os.access(p, os.X_OK), p


def test_scripts_are_executable_in_git():
    out = subprocess.run(
        ["git", "ls-files", "-s", "scripts/ensure-triage-labels.sh", "scripts/add-ticket-docs.sh"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # noqa: S607
    if not out:
        pytest.skip("not a git checkout")
    assert len(out) == 2 and all(line.startswith("100755") for line in out)


# --- label script ---


@pytest.fixture
def fake_gh(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text(FAKE_GH, encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    state = tmp_path / "labels.txt"
    state.write_text("", encoding="utf-8")
    return bin_dir, state


def run_labels(bin_dir, state, *args, deny=False, path=None):
    env = {**os.environ, "FAKE_GH_STATE": state.as_posix(), "PATH": path or f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    env.pop("FAKE_GH_DENY", None)
    if deny:
        env["FAKE_GH_DENY"] = "1"
    return subprocess.run(  # noqa: S603
        [SH, str(LABELS_SH), *args], env=env, capture_output=True, text=True, check=False
    )


@needs_sh
def test_labels_creates_only_the_missing_ones(fake_gh):
    bin_dir, state = fake_gh
    state.write_text("needs-triage\nbug\n", encoding="utf-8")
    done = run_labels(bin_dir, state, "o/r")
    assert done.returncode == 0, done.stderr
    assert state.read_text(encoding="utf-8").split() == ["needs-triage", "bug", *TRIAGE_LABELS[1:]]
    assert "exists  needs-triage" in done.stdout and "created wontfix" in done.stdout


@needs_sh
def test_labels_second_run_changes_nothing(fake_gh):
    bin_dir, state = fake_gh
    assert run_labels(bin_dir, state, "o/r").returncode == 0
    after = state.read_text(encoding="utf-8")
    done = run_labels(bin_dir, state, "o/r")
    assert done.returncode == 0 and "created" not in done.stdout
    assert state.read_text(encoding="utf-8") == after
    assert read(Path(f"{state}.calls")).count("label create") == 5


@needs_sh
def test_labels_fail_clearly_without_access(fake_gh):
    bin_dir, state = fake_gh
    done = run_labels(bin_dir, state, "o/r", deny=True)
    assert done.returncode == 1 and "cannot list the labels" in done.stderr
    assert state.read_text(encoding="utf-8") == ""


@needs_sh
def test_labels_fail_clearly_without_gh(tmp_path, fake_gh):
    bin_dir, state = fake_gh
    empty = tmp_path / "empty"
    empty.mkdir()
    done = run_labels(bin_dir, state, "o/r", path=str(empty))
    assert done.returncode == 1 and "gh CLI is not installed" in done.stderr


@needs_sh
@pytest.mark.parametrize("args", [(), ("not-a-repo",), ("a/b", "c/d")])
def test_labels_reject_bad_usage(fake_gh, args):
    bin_dir, state = fake_gh
    done = run_labels(bin_dir, state, *args)
    assert done.returncode == 64 and "usage" in done.stderr
    assert not Path(f"{state}.calls").exists()


# --- docs script ---


def run_docs(*args, cwd=None):
    return subprocess.run([SH, str(DOCS_SH), *args], capture_output=True, text=True, check=False, cwd=cwd)  # noqa: S603


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "target"
    (r / ".git").mkdir(parents=True)
    return r


@needs_sh
def test_docs_added_to_an_empty_repo_and_second_run_changes_nothing(repo):
    done = run_docs(str(repo))
    assert done.returncode == 0, done.stderr
    for g in GUIDES:
        assert read(repo / "docs" / "agents" / g) == read(TEMPLATES / g)
    assert read(repo / "AGENTS.md") == read(TEMPLATES / "agents-block.md")
    snap = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    again = run_docs(str(repo))
    assert again.returncode == 0 and "added" not in again.stdout
    assert {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()} == snap


@needs_sh
def test_docs_never_overwrite_existing_files(repo):
    (repo / "docs" / "agents").mkdir(parents=True)
    (repo / "docs" / "agents" / "domain.md").write_text("mine\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("# Repo\n\nRules.", encoding="utf-8", newline="\n")
    done = run_docs(str(repo))
    assert done.returncode == 0
    assert read(repo / "docs" / "agents" / "domain.md") == "mine\n"
    assert "kept    docs/agents/domain.md" in done.stdout
    text = read(repo / "AGENTS.md")
    assert text.startswith("# Repo\n\nRules.\n\n## Agent skills\n")


@needs_sh
def test_docs_keep_an_agents_md_that_has_the_section(repo):
    (repo / "AGENTS.md").write_text("# Repo\n\n## Agent skills\n\nCustom.\n", encoding="utf-8", newline="\n")
    done = run_docs(str(repo))
    assert done.returncode == 0 and "kept    AGENTS.md" in done.stdout
    assert read(repo / "AGENTS.md") == "# Repo\n\n## Agent skills\n\nCustom.\n"


@needs_sh
def test_docs_fail_when_target_missing_or_not_a_git_repo(tmp_path):
    missing = run_docs(str(tmp_path / "nope"))
    assert missing.returncode == 1 and "not a directory" in missing.stderr
    plain = tmp_path / "plain"
    plain.mkdir()
    done = run_docs(str(plain))
    assert done.returncode == 1 and "not the root of a git repository" in done.stderr
    assert not (plain / "docs").exists() and not (plain / "AGENTS.md").exists()


@needs_sh
def test_docs_reject_bad_usage():
    assert run_docs().returncode == 64


@needs_sh
def test_docs_work_from_a_pinned_checkout_copy(tmp_path, repo):
    pin = tmp_path / "pin"
    (pin / "scripts").mkdir(parents=True)
    shutil.copy(DOCS_SH, pin / "scripts")
    shutil.copytree(TEMPLATES, pin / "skills" / "set-up-tickets" / "templates")
    done = subprocess.run(  # noqa: S603
        [SH, "scripts/add-ticket-docs.sh", str(repo)], cwd=pin, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert (repo / "docs" / "agents" / "issue-tracker.md").is_file()
