"""The review report adds the auto-merge label on success and removes it on red.

The helper is exercised with a stand-in gh, the same pattern as test_auto_merge_workflow.py.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "review-automerge-label.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "claude-code-review.yml"

GH_STUB = """#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$*" in
  "api repos/o/r/issues/7/labels --jq --arg label automerge"*) echo "${HAS:-false}" ;;
  "api repos/o/r/issues/7/labels --jq --arg label needs merge"*) echo "${HAS:-false}" ;;
  "api repos/o/r/issues/7/labels -f labels[]=automerge") echo "added" >> "$GH_LOG" ;;
  "api repos/o/r/issues/7/labels -f labels[]=needs merge") echo "added" >> "$GH_LOG" ;;
  "api -X DELETE repos/o/r/issues/7/labels/automerge") echo "deleted" >> "$GH_LOG" ;;
  "api -X DELETE repos/o/r/issues/7/labels/needs%20merge") echo "deleted" >> "$GH_LOG" ;;
  "label create automerge"*) echo "created" >> "$GH_LOG" ;;
  "label create needs merge"*) echo "created" >> "$GH_LOG" ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
"""


def run(tmp_path: Path, label: str, state: str, has: str = "false") -> list[str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "gh").write_text(GH_STUB, encoding="utf-8", newline="\n")
    (tmp_path / "gh").chmod(0o755)
    if sys.platform == "win32":
        (tmp_path / "gh.cmd").write_text('@bash "%~dp0gh" %*\r\n', encoding="utf-8", newline="")
    log = tmp_path / "gh.log"
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "GH_LOG": str(log), "HAS": has}
    done = subprocess.run(
        ["bash", str(SCRIPT), "o/r", "7", label, state],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_success_adds_the_label_once(tmp_path):
    calls = run(tmp_path, "automerge", "success", has="false")
    assert "label create automerge" in calls[1]
    assert "api repos/o/r/issues/7/labels -f labels[]=automerge" in calls
    calls = run(tmp_path / "b", "automerge", "success", has="true")
    assert not any("label create" in c or "labels[]=automerge" in c for c in calls)


@pytest.mark.parametrize("state", ["failure", "error", "pending"])
def test_any_red_state_removes_the_label(tmp_path, state):
    calls = run(tmp_path, "automerge", state, has="true")
    assert "api -X DELETE repos/o/r/issues/7/labels/automerge" in calls


def test_red_without_the_label_is_a_noop(tmp_path):
    calls = run(tmp_path, "automerge", "failure", has="false")
    assert not any("DELETE" in c for c in calls)


def test_empty_label_does_nothing(tmp_path):
    assert run(tmp_path, "", "success") == []


def test_label_names_are_url_encoded_for_delete(tmp_path):
    calls = run(tmp_path, "needs merge", "failure", has="true")
    assert "api -X DELETE repos/o/r/issues/7/labels/needs%20merge" in calls


def test_review_workflow_wires_the_label_into_report_and_carry():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "auto-merge-label:" in text
    assert text.count("scripts/review-automerge-label.sh") == 2
    assert 'AUTO_MERGE_LABEL: ${{ inputs.auto-merge-label }}' in text
