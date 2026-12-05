#!/usr/bin/env python3
"""Search the primitives a repository could inherit, before writing new code (find-upstream).

Standard library only. Run as `python3 -I scripts/find_upstream.py <query words...>`.

It reads `.agents/primitives.json` (see docs/primitives.md) from this repository and from its parent.
The parent and pinned commit come from `.scaffold.lock`; `.agents/upstream.yaml` only names a parent
for a repository with no lock. A parent's index is read from a local cache, by default
`~/.cache/ci-workflows/primitives/<owner>__<repo>/<commit>.json`. With `--fetch` a missing file is
downloaded once from github.com for that commit and cached. Without it nothing touches the network.

It never fails on a missing cache or a missing index: it prints a one-line hint and carries on.
`--hook-digest` prints a compact listing for injection at session start. Exit 0 on a search, 2 on a
usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scaffold_lock  # noqa: E402

INDEX_PATH = Path(".agents") / "primitives.json"
UPSTREAM_PATH = Path(".agents") / "upstream.yaml"
RAW_URL = "https://raw.githubusercontent.com/{repo}/{commit}/.agents/primitives.json"
FETCH_TIMEOUT = 10
MAX_RESULTS = 10
DIGEST_MAX_LINES = 40
DIGEST_SUMMARY_MAX = 100
WEIGHT_NAME, WEIGHT_SUMMARY, WEIGHT_USE = 5, 2, 1
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
UNPINNED = "unpinned"


@dataclass(frozen=True)
class Parent:
    repo: str
    commit: str  # a commit sha, or UNPINNED when only upstream.yaml names the parent


def default_cache() -> Path:
    return Path(os.path.expanduser("~")) / ".cache" / "ci-workflows" / "primitives"


def cache_file(cache: Path, parent: Parent) -> Path:
    return cache / parent.repo.replace("/", "__") / f"{parent.commit}.json"


def read_upstream_yaml(root: Path) -> tuple[str | None, list[str]]:
    """(`repo:` value, `upstream:` entries) from the small yaml file, without a yaml parser."""
    try:
        lines = (root / UPSTREAM_PATH).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, []
    repo: str | None = None
    upstream: list[str] = []
    section = ""
    for raw in lines:
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith((" ", "\t", "-")):
            key, _, value = line.partition(":")
            section = key.strip()
            value = value.strip()
            if section == "repo" and value:
                repo = value
            if section == "upstream" and value.startswith("[") and value.endswith("]"):
                upstream += [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        elif section == "upstream" and line.lstrip().startswith("-"):
            upstream.append(line.lstrip()[1:].strip().strip("'\""))
    return repo, [u for u in upstream if REPO_RE.match(u)]


def find_parents(root: Path, hints: list[str]) -> tuple[list[Parent], str]:
    """The parents to search and a name for this repository."""
    own_repo, upstream = read_upstream_yaml(root)
    own = own_repo or "this repo"
    lock_path = root / scaffold_lock.LOCK_NAME
    if lock_path.is_file():
        try:
            lock = scaffold_lock.load_lock(lock_path)
        except scaffold_lock.ConfigError as exc:
            hints.append(f"unusable {scaffold_lock.LOCK_NAME} ({exc}); falling back to {UPSTREAM_PATH.as_posix()}")
        else:
            return [Parent(lock["parent"], lock["commit"])], own
    return [Parent(repo, UNPINNED) for repo in upstream], own


def fetch_index(parent: Parent, target: Path) -> str | None:
    """Download the parent's index for its commit into `target`. Returns an error text or None."""
    if parent.commit == UNPINNED:
        return "no pinned commit to fetch (no .scaffold.lock)"
    url = RAW_URL.format(repo=parent.repo, commit=parent.commit)
    try:
        with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT) as resp:  # noqa: S310 (https constant)
            body = resp.read().decode("utf-8")
        json.loads(body)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, target)
    except (urllib.error.URLError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return f"fetch failed: {exc}"
    return None


def load_items(path: Path) -> list[dict] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    return [i for i in items if isinstance(i, dict) and all(isinstance(i.get(k), str) for k in ("kind", "name"))]


def collect(root: Path, cache: Path, fetch: bool, hints: list[str]) -> tuple[list[tuple[str, dict]], list[Parent], str]:
    """Every (repo label, item) from this repository and its parents."""
    parents, own = find_parents(root, hints)
    found: list[tuple[str, dict]] = []
    own_items = load_items(root / INDEX_PATH)
    if own_items is None:
        hints.append(f"no {INDEX_PATH.as_posix()} in this repository; run scripts/build_primitives.py --write")
    else:
        found += [(own, i) for i in own_items]
    if not parents:
        hints.append("no parent found (no .scaffold.lock, and no upstream in .agents/upstream.yaml)")
    for parent in parents:
        path = cache_file(cache, parent)
        if not path.is_file() and parent.commit == UNPINNED:
            siblings = (
                sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime) if path.parent.is_dir() else []
            )
            path = siblings[-1] if siblings else path
        error = None
        if not path.is_file() and fetch:
            error = fetch_index(parent, path)
        items = load_items(path) if path.is_file() else None
        if items is None:
            why = error or "not cached; pass --fetch to download it once"
            hints.append(f"no primitives index for {parent.repo}@{parent.commit[:12]} at {path} ({why})")
        else:
            found += [(parent.repo, i) for i in items]
    return found, parents, own


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def score(item: dict, words: list[str]) -> int:
    name = item["name"].lower()
    summary = str(item.get("summary", "")).lower()
    use = str(item.get("use", "")).lower()
    total = 0
    for word in words:
        if word in name:
            total += WEIGHT_NAME
        if word in summary:
            total += WEIGHT_SUMMARY
        if word in use:
            total += WEIGHT_USE
    return total


def rank(found: list[tuple[str, dict]], words: list[str]) -> list[tuple[int, str, dict]]:
    scored = [(score(item, words), repo, item) for repo, item in found]
    hits = [s for s in scored if s[0] > 0]
    return sorted(hits, key=lambda s: (-s[0], s[2]["name"], s[1]))[:MAX_RESULTS]


def line(repo: str, item: dict) -> str:
    return f"{item['kind']} {item['name']} — {item.get('summary', '')} ({item.get('path', '')}) [{repo}]"


def digest(found: list[tuple[str, dict]], parents: list[Parent], own: str, hints: list[str]) -> list[str]:
    chain = " -> ".join([own] + [f"{p.repo}@{p.commit[:12]}" for p in parents]) if parents else own
    head = [
        f"Upstream chain: {chain}",
        "Before writing new code, run: python3 -I scripts/find_upstream.py <query>",
    ]
    head += [f"({h})" for h in hints[:2]]
    seen: set[tuple[str, str, str]] = set()
    body: list[str] = []
    for repo, item in sorted(found, key=lambda f: (f[0] == own, f[1]["kind"], f[1]["name"])):
        key = (repo, item["kind"], item["name"])
        if key not in seen:
            seen.add(key)
            summary = item.get("summary", "")
            if len(summary) > DIGEST_SUMMARY_MAX:
                summary = summary[: DIGEST_SUMMARY_MAX - 3].rstrip() + "..."
            body.append(f"{item['kind']} {item['name']} — {summary} [{repo}]")
    room = DIGEST_MAX_LINES - len(head)
    if len(body) > room:
        shown = max(room - 1, 0)
        body = body[:shown] + [f"... {len(body) - shown} more; search with find_upstream.py"]
    return head + body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search the primitives this repository could inherit.")
    parser.add_argument("query", nargs="*", help="words to search for")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: cwd)")
    parser.add_argument("--parents-cache", type=Path, default=None, help="cache dir for parent indexes")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--fetch", action="store_true", help="download a missing parent index once")
    parser.add_argument("--hook-digest", action="store_true", help="print a compact digest for session start")
    args = parser.parse_args(argv)
    # -I ignores PYTHONUTF8, and a piped Windows stdout defaults to a legacy codepage.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not args.query and not args.hook_digest:
        parser.error("give query words, or --hook-digest")
    hints: list[str] = []
    cache = args.parents_cache or default_cache()
    found, parents, own = collect(args.root.resolve(), cache, args.fetch, hints)
    if args.hook_digest:
        print("\n".join(digest(found, parents, own, hints)))
        return 0
    hits = rank(found, tokens(" ".join(args.query)))
    if args.json:
        results = [{"score": s, "repo": r, **i} for s, r, i in hits]
        print(json.dumps({"results": results, "hints": hints}, indent=2))
        return 0
    for _, repo, item in hits:
        print(line(repo, item))
    if not hits:
        print(f"find_upstream: no match for '{' '.join(args.query)}'")
    for hint in hints:
        print(f"find_upstream: {hint}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
