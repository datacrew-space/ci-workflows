#!/usr/bin/env bash
# Usage: scan-history-secrets.sh        (run inside a clone)
#
# Token shapes and private keys in every commit reachable from any ref, scanned one commit at a time
# so a hit names the commit. Prints "<kind> commit <12-char id>" and NEVER the match. Each commit is
# its added and removed lines (-U0, binary files as text, a merge against its first parent).
# Exit: 0 clean, 1 a hit, 2 the history could not be listed or scanned.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
commits=$(git rev-list --all) || { echo "::error::cannot list history; refusing" >&2; exit 2; }
status=0
for c in $commits; do
  rc=0
  hits=$(git -c core.quotePath=false log -1 -p -U0 --text --no-color --diff-merges=first-parent --format= "$c" |
    bash "$here/scan-secrets.sh" -) || rc=$?
  case $rc in
    0) ;;
    1) printf '%s\n' "$hits" | sed "s/ stdin\$/ commit ${c:0:12}/"; status=1 ;;
    *) echo "::error::scanning commit ${c:0:12} failed" >&2; exit 2 ;;
  esac
done
exit "$status"
