# find-upstream

An agent in a child repository should look for something a parent already ships before it writes its own.
find-upstream is the search for that: a script, a skill that says what to do with a hit, and a generated
index that keeps the search current.

| Piece | Where |
|---|---|
| Search | `scripts/find_upstream.py` (standard library only, Python 3.13) |
| Skill | `skills/find-upstream/SKILL.md` |
| Index | `.agents/primitives.json`, generated ([primitives.md](primitives.md)) |
| Keeps the index fresh | the `primitives-index` pre-commit hook, plus the staleness test in CI |

## Search

```bash
python3 -I scripts/find_upstream.py lint python            # top 10, offline
python3 -I scripts/find_upstream.py lint python --json
python3 -I scripts/find_upstream.py lint python --fetch    # download a missing parent index once
python3 -I scripts/find_upstream.py --hook-digest          # compact listing for session start
```

Words are matched against each primitive's name (weighs most), summary and use. The top 10 print as
`kind name — summary (path) [repo]`.

Where the parent comes from: `.scaffold.lock` (parent and pinned commit), else `.agents/upstream.yaml`
(parent only). The script also searches this repository's own index.

## Offline by default

A parent's index is read from `~/.cache/ci-workflows/primitives/<owner>__<repo>/<commit>.json`
(`--parents-cache DIR` changes it). If the file is missing the script prints a one-line hint and exits 0.
Only with `--fetch` does it download that commit's index from github.com, once, and cache it. Nothing
else uses the network.

## Keeping the index fresh

The `primitives-index` hook runs `build_primitives.py --root . --write` when a workflow, skill, agent,
script, hook file or Claude hook config changes, so the commit fixes the index instead of failing on it.
When the hook rewrites the file, pre-commit stops the commit once: stage the file and commit again. CI
keeps its staleness test as the backstop. A child that is itself a parent adopts the hook like any other:

```yaml
repos:
  - repo: https://github.com/datacrew-space/ci-workflows
    rev: <commit-sha>
    hooks:
      - id: primitives-index
```

## Not built yet

The SessionStart digest (`--hook-digest`) exists, but wiring it into a session, and copying the skill into
`~/.claude/skills` at bootstrap, belong to the hooks slice of the tracking work. Until then the AGENTS.md
pointer is what tells an agent to run the search.
