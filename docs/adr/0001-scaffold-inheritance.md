---
status: proposed
---

# A child repository inherits from its parent through a scaffold lock

Repositories that start from this one copy its agent prompts, docs and config, then edit the
copies. Nothing records which parent text a copy came from, so the copies drift: the on-demand
reviewer agent here still pins an older, more expensive model than the baseline repository that
copied it and kept improving it. We decide that a **child** repository records its **parent** and a
pinned commit in a **scaffold lock**, that each inherited file has one of three **kinds** with its
own rule, and that a hook and CI refuse an edit to parent-owned text unless it is **promoted**
upstream or moved into a local addendum.

## The three kinds

| Kind | What it covers | How a child inherits it | Can it drift? |
|---|---|---|---|
| **Referenced** | Reusable workflows, pre-commit hooks | `uses: ...@sha`. Never copied. | No. The child only changes its pin. |
| **Layered** | Agent prompts, `AGENTS.md`, `docs/agents/*`, config with an `extend` | The parent's text is the base. The child's addendum comes after it. | Only if someone edits the base text. |
| **Seeded** | Caller workflows, release manifests, labels | Copied once. The child owns it afterwards. | Not checked, except that pinned refs resolve. |

Layered splits in two, because not every consumer can compose at runtime:

- **Runtime-layered.** A workflow loads the parent text, then appends the child's addendum. The CI
  reviewer and responder prompts are this: the workflow already falls back to the parent's
  template when the child has none.
- **Build-time-layered.** A static file with no include mechanism, such as a plugin agent. A sync
  step writes one file: the parent text, a marker line, then the child's addendum. The lock hashes
  only the part above the marker.

## The scaffold lock

A `.scaffold.lock` at the child's root holds the parent repository, the pinned commit, and one
entry per inherited file: its path, its parent path, its kind, and the hash of the parent's text at
that commit. Scaffolding writes it. A child's parent is its immediate parent only; the checks follow
the chain upward.

## Enforcement

- **Pre-commit hook and the same check in CI**, published from this repository. A staged
  edit to the parent-owned part of a layered file fails with a message that names two ways out:
  put the change in the addendum, or run `promote`.
- **Agent hook.** Where an agent harness supports it, a pre-edit hook reads the same lock and asks
  whether a change is local to this repository and its children, or goes to every child of the
  parent.
- **`promote <file>`** opens a pull request against the parent with the child's change. It is a
  publishing action: the diff and the pull request text pass the parent's public-repo guards, and
  nothing private from the child may appear in either.
- **`sync`** moves the pin to a newer parent commit and shows the diff for every locked file.

## Engine: open

Whether the seeded and update half uses an existing template tool (Copier, Cruft) or our own script
is decided after the evaluation in the pull request that follows this one. This ADR is complete
without it: the lock, the three kinds and the enforcement rules hold either way. The engine choice
lands in this ADR before it is marked accepted, not as an addendum.

## Considered options

- **Keep copying and rely on review.** Rejected: it is the current state, and it drifted.
- **Make every layered file a reference.** Rejected: a plugin agent and a repository's own
  `AGENTS.md` must exist as files in the child.
- **A monorepo.** Rejected: children are separate repositories with their own owners and release
  cycles.

## Rollout

1. **Read-only drift report first.** For each child, hash every file that matches a parent file
   against the parent at a pinned commit and label it `match`, `diverged` or `missing`. No hook yet.
   Expect a large first number. Cluster the findings and fix the rules before any hook blocks.
2. **Pilot 1: the on-demand reviewer agent.** The child's copy is newer and already uses
   `model: inherit`. Promote its current text into this repository, then make the child's copy a
   locked, build-time-layered file.
3. **Pilot 2: the CI reviewer prompt**, which is runtime-layered.
4. Ship the lock format, the hook, `promote` and `sync` as separate pull requests under one
   tracking issue, then migrate children one at a time, each as its own reviewed pull request.

Each pilot is a test of this decision. A pilot that shows the three kinds or the lock are wrong
amends this ADR with a dated addendum.

## Consequences

- Improving a child's copy of inherited text no longer silently diverges from the parent: it
  either goes upstream or becomes a labelled local addendum.
- A child cannot take a parent change without moving its pin, so every child has a visible
  version of the parent.
- Migration is real work per repository, and the first drift report will show how much.
