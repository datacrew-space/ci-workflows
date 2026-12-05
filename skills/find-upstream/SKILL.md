---
name: find-upstream
description: Search the parent repositories' primitives (workflows, hooks, skills, agents, scripts) before writing new code, and reuse what exists. Use before you write a CI workflow, hook, script, agent prompt or lint config, when the owner asks "does a parent already have this", "is there an upstream for this", or when a parent-owned file would need to change.
---

# Find upstream

A repository built from a scaffold inherits from a parent chain. The parent publishes what it offers in
`.agents/primitives.json` ([docs/primitives.md](../../docs/primitives.md)). Search it first: writing a
second copy of something a parent already ships is how repositories drift.

## When

Before you write a workflow, a pre-commit hook, a script, an agent prompt, a skill or a lint or CI
config. Also when a task says "add a check for X" or "set up Y". A search costs a second.

## Run it

```bash
python3 -I scripts/find_upstream.py <query words>          # top 10 matches, offline
python3 -I scripts/find_upstream.py <query words> --json   # machine-readable
python3 -I scripts/find_upstream.py <query words> --fetch  # download a missing parent index once
```

It searches this repository's own `.agents/primitives.json` and each parent's. The parent and the pinned
commit come from `.scaffold.lock`; `.agents/upstream.yaml` is only a fallback that names a parent when
there is no lock. A parent's index is read from `~/.cache/ci-workflows/primitives/<owner>__<repo>/<commit>.json`.
With no cache the script prints a one-line hint and does not fail: run it again with `--fetch`, or copy
the file in by hand. Use `--root DIR` and `--parents-cache DIR` to point elsewhere.

Each hit reads `kind name — summary (path) [repo]`. Try two or three different words (the thing, its
tool, its trigger) before you decide nothing exists.

## What to do with a hit

Import or call it. Do not rewrite it.

| Kind | Use it by |
|---|---|
| workflow | `uses: <repo>/.github/workflows/<file>@<sha>`, pinned to the commit in `.scaffold.lock` |
| hook | add `repo: <repo>`, `rev: <sha>`, `hooks: [{id: <id>}]` to `.pre-commit-config.yaml` |
| script | run it from a checkout of the parent at the pinned commit; do not copy it |
| skill, agent | read it and follow it; an agent file is layered, the parent text is the base |

The `use` field of the item says which. If a hit is close but not exact, say what is missing before you
build anything.

## When a parent-owned file must change

A file listed in `.scaffold.lock` is the parent's text. The `scaffold-lock` check fails a child whose copy
no longer matches the parent at the pinned commit (see
[ADR 0001](../../docs/adr/0001-scaffold-inheritance.md)). There are two ways out:

1. **Addendum in this repository.** If the change is local to this repository and its children, put it in
   the addendum below the marker line. The text above the marker stays the parent's.
2. **Promote it upstream.** If every child would want the change, it goes to the parent: open a pull
   request against the parent and merge it there (the ADR's `promote` command does this once built; until
   then do it by hand), then move the pin in `.scaffold.lock` to the new parent commit (the ADR's
   `sync`, also not built yet) so the file matches. Do not edit the parent-owned text in place and do not
   edit the lock's hash to make the check pass.

When unsure which, ask the owner one question with your recommendation.

## If nothing matches

Build it. If the new thing is general, say so in the pull request so it can be promoted to the parent.
