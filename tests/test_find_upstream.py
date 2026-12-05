"""Tests for scripts/find_upstream.py. Tmp dirs and a fake cache only; the network is blocked."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "find_upstream.py"
spec = importlib.util.spec_from_file_location("find_upstream", SCRIPT)
fu = importlib.util.module_from_spec(spec)
sys.modules["find_upstream"] = fu
spec.loader.exec_module(fu)

COMMIT = "a" * 40
PARENT = "example-org/parent-repo"


def item(kind: str, name: str, summary: str = "x", use: str = "y", path: str = "p") -> dict:
    return {"kind": kind, "name": name, "path": path, "summary": summary, "use": use}


def write_index(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "items": items}), encoding="utf-8")


def write_lock(root: Path, parent: str = PARENT, commit: str = COMMIT) -> None:
    (root / ".scaffold.lock").write_text(
        json.dumps({"version": 1, "parent": parent, "commit": commit, "files": []}), encoding="utf-8"
    )


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(fu.urllib.request, "urlopen", boom)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "child"
    root.mkdir()
    cache = tmp_path / "cache"
    return root, cache


def run(capsys, root: Path, cache: Path, *args: str) -> str:
    assert fu.main([*args, "--root", str(root), "--parents-cache", str(cache)]) == 0
    return capsys.readouterr().out


def test_ranking_name_beats_summary_and_use(repo, capsys):
    root, cache = repo
    write_lock(root)
    write_index(
        fu.cache_file(cache, fu.Parent(PARENT, COMMIT)),
        [
            item("skill", "other", summary="mentions lint here", use="lint"),
            item("hook", "lint-all", summary="does things"),
            item("script", "unrelated"),
        ],
    )
    out = [ln for ln in run(capsys, root, cache, "lint").splitlines() if not ln.startswith("find_upstream:")]
    assert out[0].startswith("hook lint-all — does things (p) [example-org/parent-repo]")
    assert out[1].startswith("skill other")
    assert len(out) == 2


def test_top_ten_and_own_index_searched(repo, capsys):
    root, cache = repo
    write_index(root / ".agents" / "primitives.json", [item("script", f"deploy-{n}") for n in range(15)])
    out = run(capsys, root, cache, "deploy").splitlines()
    hits = [line for line in out if line.startswith("script ")]
    assert len(hits) == 10
    assert all(line.endswith("[this repo]") for line in hits)


def test_missing_cache_prints_hint_and_does_not_raise(repo, capsys):
    root, cache = repo
    write_lock(root)
    out = run(capsys, root, cache, "anything")
    assert "find_upstream: no primitives index for example-org/parent-repo@aaaaaaaaaaaa" in out
    assert "--fetch" in out


def test_fetch_off_by_default_even_with_missing_cache(repo, capsys):
    root, cache = repo
    write_lock(root)
    run(capsys, root, cache, "x")  # no_network fixture raises if urlopen is called


def test_fetch_downloads_once_and_caches(repo, capsys, monkeypatch):
    root, cache = repo
    write_lock(root)
    calls: list[str] = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"version": 1, "items": [item("hook", "fetched-hook")]}).encode()

    def fake(url, timeout):
        calls.append(url)
        return Resp()

    monkeypatch.setattr(fu.urllib.request, "urlopen", fake)
    out = run(capsys, root, cache, "fetched", "--fetch")
    assert "hook fetched-hook" in out
    assert calls == [f"https://raw.githubusercontent.com/{PARENT}/{COMMIT}/.agents/primitives.json"]
    run(capsys, root, cache, "fetched", "--fetch")
    assert len(calls) == 1


def test_fetch_failure_is_a_hint(repo, capsys, monkeypatch):
    root, cache = repo
    write_lock(root)

    def fail(url, timeout):
        raise fu.urllib.error.URLError("offline")

    monkeypatch.setattr(fu.urllib.request, "urlopen", fail)
    out = run(capsys, root, cache, "x", "--fetch")
    assert "fetch failed" in out


def test_lock_fallback_to_upstream_yaml(repo, capsys):
    root, cache = repo
    (root / ".agents").mkdir()
    (root / ".agents" / "upstream.yaml").write_text(
        f"repo: example-org/child\nupstream:\n  - {PARENT}  # parent\n", encoding="utf-8"
    )
    write_index(fu.cache_file(cache, fu.Parent(PARENT, fu.UNPINNED)), [item("agent", "reviewer-bot")])
    out = run(capsys, root, cache, "reviewer")
    assert f"agent reviewer-bot — x (p) [{PARENT}]" in out


def test_broken_lock_falls_back_with_hint(repo, capsys):
    root, cache = repo
    (root / ".scaffold.lock").write_text("not json", encoding="utf-8")
    (root / ".agents").mkdir()
    (root / ".agents" / "upstream.yaml").write_text(f"upstream: [{PARENT}]\n", encoding="utf-8")
    write_index(fu.cache_file(cache, fu.Parent(PARENT, fu.UNPINNED)), [item("hook", "some-hook")])
    out = run(capsys, root, cache, "some")
    assert "unusable .scaffold.lock" in out
    assert "hook some-hook" in out


def test_no_parent_hint(repo, capsys):
    root, cache = repo
    out = run(capsys, root, cache, "x")
    assert "no parent found" in out


def test_json_output(repo, capsys):
    root, cache = repo
    write_lock(root)
    write_index(fu.cache_file(cache, fu.Parent(PARENT, COMMIT)), [item("hook", "lint")])
    data = json.loads(run(capsys, root, cache, "lint", "--json"))
    assert data["results"][0]["name"] == "lint"
    assert data["results"][0]["repo"] == PARENT
    assert len(data["hints"]) == 1 and "no .agents/primitives.json" in data["hints"][0]


def test_digest_is_capped(repo, capsys):
    root, cache = repo
    write_lock(root)
    write_index(fu.cache_file(cache, fu.Parent(PARENT, COMMIT)), [item("script", f"tool-{n:03d}") for n in range(100)])
    out = run(capsys, root, cache, "--hook-digest").splitlines()
    assert len(out) <= fu.DIGEST_MAX_LINES
    assert out[0] == f"Upstream chain: this repo -> {PARENT}@aaaaaaaaaaaa"
    assert out[-1].startswith("... ") and "more" in out[-1]


def test_digest_small_index_lists_everything(repo, capsys):
    root, cache = repo
    write_lock(root)
    write_index(fu.cache_file(cache, fu.Parent(PARENT, COMMIT)), [item("hook", "a"), item("skill", "b")])
    out = run(capsys, root, cache, "--hook-digest")
    assert "hook a — x [example-org/parent-repo]" in out
    assert "more" not in out


def test_query_required_without_digest(repo):
    root, cache = repo
    with pytest.raises(SystemExit) as exc:
        fu.main(["--root", str(root)])
    assert exc.value.code == 2
