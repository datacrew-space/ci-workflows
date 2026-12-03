---
name: set-up-tickets
description: Give a repository ticket setup, meaning the five triage labels, the docs/agents guides (issue tracker, triage labels, domain docs) and an Agent skills block in AGENTS.md, and check that the upstream mattpocock-skills plugin is installed. Use when the owner asks to "set up tickets", "add the triage labels", "make this repo ready for the issue dispatcher", or when a repository has no ready-for-agent label.
---

# Set up tickets

The issue dispatcher only picks up `ready-for-agent` tickets, so the labels and the guides the ticket
skills read belong with it. Steps are AUTO (an agent or script can do it) or OWNER (only a person can).

## Rules

- Upstream skills are used as installed, never copied or edited here. The upstream repository is
  `mattpocock/skills` (MIT). The templates here are adapted from its setup skill and keep its credit.
- Plugins are installed in your agent tool, not from this repository.
- Creating labels changes the repository: ask first. Never overwrite a file that already exists.

## Steps

| # | Who | Step | Done when |
|---|-----|------|-----------|
| 1 | AUTO | **Check the upstream plugin.** Look for the `mattpocock-skills` plugin in the agent tool's plugin list | The plugin is listed. If not, tell the owner to install it from `mattpocock/skills` in their agent tool, and stop here |
| 2 | OWNER | **Approve creating the labels** on the repository | The owner said yes |
| 3 | AUTO | **Create the missing labels**: `bash scripts/ensure-triage-labels.sh OWNER/REPO` from a checkout of this repository, pinned to a commit SHA | `gh label list --repo OWNER/REPO` shows the five labels; a second run prints only `exists` lines |
| 4 | AUTO | **Add the guides and the AGENTS.md block** in a branch of the target: `sh scripts/add-ticket-docs.sh TARGET_DIR` | The output lists each file as `added` or `kept`; a second run prints only `kept`; open the change as a normal reviewed PR |
| 5 | AUTO | **Edit the guides** where the repository differs (label names, tracker), only in files marked `added` | The guides match how the repository really works |

## If a step fails

- `gh` missing or without access: the label script exits 1 and says so. Sign in with `gh auth login`.
- `add-ticket-docs.sh` says the target is not a git repository: pass the repository root.
