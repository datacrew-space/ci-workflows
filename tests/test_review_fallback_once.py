"""Tests for the single-shot reviewer fallback.

The script is exercised end to end with a real git repo and a stub ``curl`` so the truncating and
error paths are covered without a model or network.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review-fallback-once.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is required to run the fallback script")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    (repo / "file.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "main")
    _git(repo, "checkout", "-q", "-b", "feature")
    return repo


def _curl_stub(tmp_path: Path, response: dict) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "curl"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'out=""\n'
        "while [ $# -gt 0 ]; do\n"
        '  if [ "$1" = "-o" ]; then out="$2"; shift 2\n'
        '  elif [ "$1" = "--data-binary" ]; then cp "${2#@}" "$STUB_PAYLOAD"; shift 2\n'
        "  else shift; fi\n"
        "done\n"
        'printf \'%s\' "$STUB_BODY" > "$out"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return bin_dir


def _env(tmp_path: Path, bin_dir: Path, response: dict, review_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
            "STUB_BODY": json.dumps(response),
            "STUB_PAYLOAD": str(tmp_path / "payload.json"),
            "FALLBACK_BASE_URL": "http://fallback.test",
            "FALLBACK_MODEL": "claude-house",
            "FALLBACK_AUTH_TOKEN": "test-token",
            "REVIEW_DIR": str(review_dir),
            "BASE_BRANCH": "main",
            "PR_NUMBER": "1",
            "GITHUB_REPOSITORY": "example/repo",
            "PR_TITLE": "A change",
            "PR_BODY": "Body",
        }
    )
    return env


def _run(repo: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([BASH or "bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True)


def test_writes_review_and_verdict(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "file.txt").write_text("one\ntwo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "change")
    review_dir = tmp_path / "review"
    review_dir.mkdir()
    response = {
        "type": "message",
        "content": [{"type": "text", "text": "## Findings\n\nNone.\n\nVERDICT: approved\n"}],
    }
    env = _env(tmp_path, _curl_stub(tmp_path, response), response, review_dir)

    result = _run(repo, env)

    assert result.returncode == 0, result.stderr
    assert "None." in (review_dir / "review.md").read_text(encoding="utf-8")
    assert (review_dir / "verdict").read_text(encoding="utf-8").strip() == "approved"


def test_large_diff_is_truncated_without_sigpipe(tmp_path: Path) -> None:
    """The old pipe into `head -c` died with SIGPIPE under `set -o pipefail` on big diffs."""
    repo = _repo(tmp_path)
    (repo / "big.txt").write_text("x" * 200_000, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "big change")
    review_dir = tmp_path / "review"
    review_dir.mkdir()
    response = {"type": "message", "content": [{"type": "text", "text": "ok\nVERDICT: approved"}]}
    env = _env(tmp_path, _curl_stub(tmp_path, response), response, review_dir)
    env["MAX_DIFF_CHARS"] = "1000"

    result = _run(repo, env)

    assert result.returncode == 0, result.stderr
    assert (review_dir / "verdict").read_text(encoding="utf-8").strip() == "approved"
    payload = json.loads((tmp_path / "payload.json").read_text(encoding="utf-8"))
    user_prompt = payload["messages"][0]["content"]
    assert "x" * 2000 not in user_prompt, "the diff was not truncated before sending"
    assert len(user_prompt) < 4000


def test_error_response_fails_loudly(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "file.txt").write_text("one\ntwo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "change")
    review_dir = tmp_path / "review"
    review_dir.mkdir()
    response = {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}
    env = _env(tmp_path, _curl_stub(tmp_path, response), response, review_dir)

    result = _run(repo, env)

    assert result.returncode != 0
    assert "slow down" in result.stderr
