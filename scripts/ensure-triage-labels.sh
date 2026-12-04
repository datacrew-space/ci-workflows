#!/bin/sh
# Create the triage labels listed in triage-labels.md that the repository lacks, using `gh`.
# Labels that exist are left alone, so a second run changes nothing.
# Usage: bash scripts/ensure-triage-labels.sh OWNER/REPO
# Exit codes: 0 done, 64 bad usage, 1 gh missing, not signed in, or without access to the repository, 2 a label could not be created.
set -u

if [ $# -ne 1 ]; then
  echo "usage: ensure-triage-labels.sh OWNER/REPO" >&2
  exit 64
fi
case $1 in
  */*/* | /* | */ | *[!A-Za-z0-9_./-]* | *[[:space:]]*)
    echo "usage: ensure-triage-labels.sh OWNER/REPO" >&2
    exit 64
    ;;
  */*) ;;
  *)
    echo "usage: ensure-triage-labels.sh OWNER/REPO" >&2
    exit 64
    ;;
esac
repo_args="--repo $1"

if ! command -v gh >/dev/null 2>&1; then
  echo "ensure-triage-labels: the gh CLI is not installed or not on PATH" >&2
  exit 1
fi

# shellcheck disable=SC2086 # repo_args is empty or two words on purpose
if ! existing=$(gh label list $repo_args --limit 500 --json name --jq '.[].name'); then
  echo "ensure-triage-labels: cannot list the labels; sign in with 'gh auth login' and check you can access the repository" >&2
  exit 1
fi

status=0
while IFS='|' read -r name color description; do
  if printf '%s\n' "$existing" | grep -Fxq "$name"; then
    echo "exists  $name"
    continue
  fi
  # shellcheck disable=SC2086
  if gh label create "$name" $repo_args --color "$color" --description "$description" >/dev/null; then
    echo "created $name"
  else
    echo "ensure-triage-labels: could not create $name" >&2
    status=2
  fi
done <<'LABELS'
needs-triage|ededed|Maintainer needs to evaluate this issue
needs-info|d876e3|Waiting on reporter for more information
ready-for-agent|0e8a16|Fully specified, ready for an AFK agent
ready-for-human|fbca04|Requires human implementation
wontfix|ffffff|Will not be actioned
LABELS
exit "$status"
