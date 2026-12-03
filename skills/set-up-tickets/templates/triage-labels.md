<!-- Adapted from setup-matt-pocock-skills (https://github.com/mattpocock/skills, MIT License, Copyright (c) 2026 Matt Pocock). -->

# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Skill role                 | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.

The labels are created, when missing, by `sh docs/agents/ensure-triage-labels.sh` (needs `gh` signed in with
write access to the repository). It never changes a label that exists.

Missing labels are created by `scripts/ensure-triage-labels.sh OWNER/REPO` from a checkout of
`datacrew-space/ci-workflows` (it needs `gh` signed in with write access, and never changes a label that
exists).
