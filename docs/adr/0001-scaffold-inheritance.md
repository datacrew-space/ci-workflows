---
status: accepted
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

## Engine

The scaffold lock is our own file and the single record of inheritance. We build the lock, the
drift check, `promote`, `sync` and the layered-file generator ourselves, and we do not depend on
Copier or Cruft for existing repositories. Copier stays a candidate for seeding brand-new children
only, to be revisited after the pilots.

Why, from the evaluation (read 2026-12-04):

- **Adopting a hand-copied repository is not first-class in Copier.** The adoption command is an
  open proposal (<https://github.com/copier-org/copier/issues/2486>). The workarounds are a forced
  re-copy or a hand-written `.copier-answers.yml` that points at the parent commit the copy came
  from. Retroactive adoption is our main need.
- **Chaining is hand-wired.** Two levels of template work only through meta-templates, one answers
  file per level (<https://github.com/copier-org/copier/issues/934>, open).
- **No drift detection.** `copier check-update` only reports that a newer template exists. Cruft's
  `diff --exit-code` fails on local differences but has no notion of parent-owned versus child-owned
  text.
- **No layering and no per-file "never edit" flag.** `_skip_if_exists` gives the seeded behaviour
  only. Base-plus-addendum is not supported.
- **A second record.** Copier's answers file would sit beside our lock and have to be kept in step
  with it, for a benefit limited to the seeded half.
- Health: Copier is maintained (9.19.1, 2026-10-13, Python 3.10 or newer, about 95 open issues).
  Cruft's last release is 2024-12-25. Windows support is unconfirmed for both.

What we build: the lock and its hash check, the layered-file generator, `promote`, `sync`, and a
script that finds the parent commit each existing copy came from. What stays outside any tool:
referenced files (`uses: ...@sha` and hooks).

## Considered options

- **Keep copying and rely on review.** Rejected: it is the current state, and it drifted.
- **Make every layered file a reference.** Rejected: a plugin agent and a repository's own
  `AGENTS.md` must exist as files in the child.
- **Copier or Cruft as the engine.** Rejected for existing repositories, for the reasons under
  *Engine*; kept as a candidate for seeding new children.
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

## Addendum (2026-12-04)

Decided while building the lock check (the first pilot slice).

- **Lock format.** `.scaffold.lock` is JSON (the standard library reads and writes it; `tomllib`
  only reads TOML): `version`, `parent`, `commit`, and `files`, each with `path`, `parent_path`,
  `kind` and `hash`. The check covers `build-layered` files; other kinds are recorded, not checked.
- **Marker.** One HTML comment line: `<!-- scaffold-lock: parent=<owner/repo> commit=<sha>; ... -->`.
  It contains no three-dash run, because frontmatter readers split on that. A layered file must
  contain it; an empty addendum is valid. Its commit must equal the lock's.
- **Normalisation.** Both sides are hashed with LF endings and exactly one trailing newline, so a
  Windows checkout does not fail falsely.
- **Frontmatter belongs to the parent.** It sits above the marker, so a child cannot override
  `model:` or another field locally. Known limitation: a child that needs a different value must
  `promote` it or leave the lock. A per-child frontmatter override is not designed yet.
- **Two checks.** The offline hook trusts the hash stored in the lock, so a child can edit the
  hash. The gate is the same check run in CI with `--verify-parent`, which recomputes the hash from
  the parent's file at the pinned commit. Wiring that CI step into a child is part of migrating it.
- **Report-before-block still holds.** The hook checks only files listed in a lock, and no child
  has one until it is migrated, so shipping it before the drift report blocks nothing.

## Addendum (2026-12-04, find-upstream)

Decided while building the find-upstream work, so an agent in a child finds what it could inherit
before it writes new code.

- **One record of the parent.** A child's parent and pinned commit are recorded in `.scaffold.lock`
  and nowhere else. `.agents/upstream.yaml` is only a fallback that names the parent for a
  repository with no lock, so nothing keeps two records.
- **A primitives index.** Each parent publishes `.agents/primitives.json`, generated from what the
  repository already declares (workflows, hooks, skills, agents, scripts) and never written by hand.
  A test fails when the committed file is stale. See `docs/primitives.md`.
- **Where the instructions live.** The inheritance instructions and hooks (the find-upstream skill,
  a SessionStart digest and PreToolUse prompts) live in this repository, not in agent-baseline,
  because app and infrastructure repositories need them too and do not all start from agent-baseline.
- **Where the hook runs from is still open.** Whether it runs at user level, through the existing
  `configs/claude/settings.base.json` and `scripts/bootstrap_claude_settings.py`, or is seeded into
  each child is decided in the hooks slice. Either way it reuses that installer and does not add a
  second one.

## Addendum (2026-12-04, inheritance hooks)

Settles the open question in the find-upstream addendum: where the hooks run from.

- **User level, through the existing installer.** The SessionStart digest and the PreToolUse gate
  ship in `configs/claude/settings.base.json` with their scripts in `configs/claude/hooks/`, and
  `scripts/bootstrap_claude_settings.py` installs them like the compaction hooks. There is no second
  installer and nothing is seeded into each child.
- **The locked-text gate is the only blocking behaviour.** A write or edit that changes the text above
  a scaffold-lock marker in a file listed in `.scaffold.lock` returns `permissionDecision: "ask"`,
  worded like the commit check: move the change below the marker (an addendum, for the repo and its
  children) or promote it to the parent (every child). It asks and never denies.
- **Everything else is advisory and offline.** The new-file note and the session digest only add
  context. Any error, a missing lock, a missing `scripts/find_upstream.py` or malformed input makes a
  hook exit 0 with no output, so no hook can break a session or an edit.

## Addendum (2026-12-23, why `sync` and not Copier)

Records the reasons behind *Engine*, which lists Copier's limits but not what the owner asked for.
The decision does not change.

**What the owner asked for (2026-12-04).** The question came up because a child's copy of an agent
prompt was newer than its parent's. The requirements were:

1. Text flows one way, from parent to child. Two-way adoption is confusing.
2. A child does not overwrite the parent's text without being asked whether the change should go
   upstream and reach every child.
3. The check runs at commit time, on every file that comes from the parent.
4. A child loads the parent's text and adds its own changes below it.
5. It can be applied to many repositories that already hold hand-made copies.

Requirements 2, 3 and 4 decide it. Copier merges a new template version into a child. It does not
know which lines the parent owns, does not object when a child edits them, and has no base-plus-addendum
file. The lock, the commit check and `promote` are needed with or without Copier, and `sync` moves the
pin that they read.

**Where the evaluation disagreed.** The evaluation recommended Copier for seeding *and* for updating
seeded files, with the layering, the drift check and `promote` built by hand. This ADR narrowed that to
seeding new children, to avoid a second record beside the lock. The owner accepted the narrower version.

**What is known now that was not known then.**

- `sync` and `promote` are not built yet (#129). Until they are, nothing moves a layered file's pin.
- Renovate has a `copier` manager, so an update can arrive as a pull request without a tool of ours.
  This was tested with Copier alone (9.19.2, in throwaway repositories), not through hosted Renovate.
- Adopting an existing copy worked with a hand-written `.copier-answers.yml`. It is still a workaround,
  but a smaller obstacle than *Engine* suggests.
- A workflow pin written literally in the template conflicts once the child has moved its own pin. A pin
  stored as a Copier answer merged cleanly.

**What stays open.** Seeded files (caller workflows, shared config) are copied once and then not updated
by anything. Renovate moves the pins inside them, but a new input, permission or trigger does not
arrive. Whether Copier updates those files is not decided here. If it does, a file is recorded in the
lock or in Copier's answers file, never in both, and layered files stay with the lock.
