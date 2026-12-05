## Agent skills

### Issue tracker

Issues and specs are GitHub issues, used through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the root. See `docs/agents/domain.md`.

### Find upstream

Before you write new code (a workflow, hook, script, agent prompt or config), search what a parent already ships: `python3 -I <parent checkout>/scripts/find_upstream.py --root . <query>`. Reuse a hit instead of rewriting it. See the `find-upstream` skill in the parent repository.
