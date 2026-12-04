#!/bin/sh
# Add the ticket guides and the AGENTS.md "Agent skills" block to a repository. Never overwrites a file.
# Usage: sh scripts/add-ticket-docs.sh TARGET_DIR   (TARGET_DIR is the root of a git repository)
# Templates come from skills/set-up-tickets/templates next to this script, so a pinned checkout is enough.
# A second run changes nothing. Exit codes: 0 done, 64 bad usage, 1 target missing or not a git repo.
set -eu

if [ $# -ne 1 ]; then
  echo "usage: add-ticket-docs.sh TARGET_DIR" >&2
  exit 64
fi
target=$1
if [ ! -d "$target" ]; then
  echo "add-ticket-docs: $target is not a directory" >&2
  exit 1
fi
if [ ! -e "$target/.git" ]; then
  echo "add-ticket-docs: $target is not the root of a git repository (no .git)" >&2
  exit 1
fi

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
templates="$here/../skills/set-up-tickets/templates"
if [ ! -d "$templates" ]; then
  echo "add-ticket-docs: templates not found at $templates" >&2
  exit 1
fi

mkdir -p "$target/docs/agents"
for name in issue-tracker triage-labels domain; do
  dest="$target/docs/agents/$name.md"
  if [ -e "$dest" ]; then
    echo "kept    docs/agents/$name.md"
  else
    cp "$templates/$name.md" "$dest"
    echo "added   docs/agents/$name.md"
  fi
done

agents="$target/AGENTS.md"
if [ -f "$agents" ] && grep -Eq '^## Agent skills[[:space:]]*$' "$agents"; then
  echo "kept    AGENTS.md (has an Agent skills section)"
else
  if [ -s "$agents" ]; then
    # keep one blank line between the old text and the block
    [ -n "$(tail -c 1 "$agents")" ] && printf '\n' >> "$agents"
    printf '\n' >> "$agents"
  fi
  cat "$templates/agents-block.md" >> "$agents"
  echo "added   AGENTS.md (Agent skills section)"
fi
