#!/usr/bin/env bash
# Usage: review-automerge-label.sh <owner/repo> <pr-number> <label> <state>
#
# Adds <label> when <state> is "success" and removes it for any other state.
# An empty label is a no-op, so callers opt in. The label is what the auto-merge
# caller (examples/auto-merge-caller.yml) watches; branch protection still decides
# whether the PR may merge.
set -euo pipefail

repo="${1:?repo}"
pr="${2:?pr number}"
label="${3-}"
state="${4:?state}"

[ -n "$label" ] || exit 0

has_label() {
  local label_json
  label_json=$(python3 -c 'import json, sys; print(json.dumps(sys.argv[1]))' "$label")
  gh api "repos/$repo/issues/$pr/labels" --jq "[.[].name] | index($label_json) != null"
}

if [ "$state" = success ]; then
  if [ "$(has_label)" != true ]; then
    gh label create "$label" --repo "$repo" --color 0E8A16 \
      --description "Approved by CI review; auto-merge when required checks pass" \
      > /dev/null 2>&1 || true
    gh api "repos/$repo/issues/$pr/labels" -f "labels[]=$label" > /dev/null
  fi
elif [ "$(has_label)" = true ]; then
  encoded=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$label")
  gh api -X DELETE "repos/$repo/issues/$pr/labels/$encoded" > /dev/null
fi
