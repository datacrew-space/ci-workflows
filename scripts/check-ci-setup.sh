#!/usr/bin/env bash
#
# Read-only check of one repository's review-loop setup. Prints one line per item:
#   PASS      the item is as it should be
#   MISSING   the item is absent or wrong (a required one makes the exit status non-zero)
#   UNKNOWN   a GitHub call failed, so nothing can be said (also makes a required item fail the run)
#   WARN/INFO a leftover, a template in use, or a choice (never fails the run)
# It calls only `gh secret list`, `gh variable list` and read-only `gh api` GETs. It asks for secret
# NAMES, never values, and prints no value except the variable CI_CODE_REVIEWER_ENABLED.
# The reviewer is ON by default: CI_CODE_REVIEWER_ENABLED unset, `true` or any other value is on (PASS);
# only `false` turns it off, which is a WARN (it never fails the run, since off is a legitimate choice;
# the "latest review" proof below still fails, because an off reviewer posts none).
# Secrets and variables count when set on the repository or, if the token can see them, on its organization.
# Usage: scripts/check-ci-setup.sh OWNER/NAME
# Set CI_REVIEWER_LOGIN to the reviewer App's login (with [bot]) if you did not name it ci-code-reviewer.

set -euo pipefail

REPO="${1:-}"
if [[ ! "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "usage: $(basename "$0") OWNER/NAME" >&2
  exit 2
fi
if ! command -v gh >/dev/null 2>&1; then
  echo "the GitHub CLI (gh) is required: https://cli.github.com" >&2
  exit 2
fi

REVIEWER_LOGIN="${CI_REVIEWER_LOGIN:-ci-code-reviewer[bot]}"
DEFAULT_CALLER="claude-code-review.yml"   # tried first; any file name works if it calls the reusable workflow
DEFAULT_REVIEWER_PROMPT=".agents/agents/code-reviewer.md"
DEFAULT_RESPONDER_PROMPT=".agents/agents/review-responder.md"
FAILED=0

report() { # STATUS ITEM DETAIL [required]
  printf '%-8s %s%s\n' "$1" "$2" "${3:+  ($3)}"
  if [[ "${4:-}" == required && ( "$1" == MISSING || "$1" == UNKNOWN ) ]]; then FAILED=1; fi
}

# gh_try ARGS...: run gh, keep stdout in OUT and stderr in ERR, status in RC. Never exits the script.
gh_try() {
  local errfile
  errfile="$(mktemp)"
  RC=0
  OUT="$(gh "$@" 2>"$errfile")" || RC=$?
  ERR="$(<"$errfile")"
  rm -f "$errfile"
}
not_found() {
  if [[ "$ERR" == *"404"* ]]; then return 0; fi
  return 1
}

# ── secrets and variables ────────────────────────────────────────────────
gh_try secret list --repo "$REPO" --json name --jq '.[].name'
if (( RC != 0 )); then
  SECRETS_OK=0
else
  SECRETS_OK=1; SECRET_NAMES="$OUT"
fi
# Organization-level names visible to the repository (empty when the token cannot list them: a repository
# admin often cannot, so a missing item is then reported with that caveat instead of as a plain MISSING).
ORG_SECRET_NAMES=""; ORG_SECRETS_OK=0
gh_try api "repos/$REPO/actions/organization-secrets" --jq '.secrets[].name'
if (( RC == 0 )); then ORG_SECRETS_OK=1; ORG_SECRET_NAMES="$OUT"; fi
ORG_VAR_NAMES=""; ORG_VARS_OK=0
gh_try api "repos/$REPO/actions/organization-variables" --jq '.variables[].name'
if (( RC == 0 )); then ORG_VARS_OK=1; ORG_VAR_NAMES="$OUT"; fi
NOT_VISIBLE="not set on the repository; organization-level values are not visible to this token"
for name in INFISICAL_CLIENT_ID INFISICAL_CLIENT_SECRET; do
  if (( ! SECRETS_OK )); then
    report UNKNOWN "secret $name" "could not list secrets: needs admin rights on the repository" required
  elif grep -Fxq "$name" <<<"$SECRET_NAMES"; then
    report PASS "secret $name" "" required
  elif grep -Fxq "$name" <<<"$ORG_SECRET_NAMES"; then
    report PASS "secret $name" "organization-level" required
  else
    report MISSING "secret $name" "$( (( ORG_SECRETS_OK )) || echo "$NOT_VISIBLE")" required
  fi
done

gh_try variable list --repo "$REPO" --json name --jq '.[].name'
if (( RC != 0 )); then
  VARS_OK=0
else
  VARS_OK=1; VAR_NAMES="$OUT"
fi
for name in INFISICAL_DOMAIN INFISICAL_PROJECT_SLUG; do
  if (( ! VARS_OK )); then
    report UNKNOWN "variable $name" "could not list variables" required
  elif grep -Fxq "$name" <<<"$VAR_NAMES"; then
    report PASS "variable $name" "" required
  elif grep -Fxq "$name" <<<"$ORG_VAR_NAMES"; then
    report PASS "variable $name" "organization-level" required
  else
    report MISSING "variable $name" "$( (( ORG_VARS_OK )) || echo "$NOT_VISIBLE")" required
  fi
done

# report_switch VALUE WHERE: the reviewer is on unless the value is exactly `false`.
report_switch() {
  if [[ "$1" == false ]]; then
    report WARN "variable CI_CODE_REVIEWER_ENABLED" "false ($2): the reviewer is off; delete it or set it to anything else to turn it on"
  elif [[ "$1" == true ]]; then
    report PASS "variable CI_CODE_REVIEWER_ENABLED" "true ($2)"
  else
    report PASS "variable CI_CODE_REVIEWER_ENABLED" "$2 value: the reviewer is on (only false turns it off)"
  fi
}
if (( ! VARS_OK )); then
  report UNKNOWN "variable CI_CODE_REVIEWER_ENABLED" "could not list variables" required
  report UNKNOWN "old variable CLAUDE_REVIEW_ENABLED" "could not list variables"
else
  # A repository variable overrides an organization one of the same name, as in a workflow's `vars`.
  if grep -Fxq CI_CODE_REVIEWER_ENABLED <<<"$VAR_NAMES"; then
    gh_try api "repos/$REPO/actions/variables/CI_CODE_REVIEWER_ENABLED" --jq .value
    if (( RC != 0 )); then
      report UNKNOWN "variable CI_CODE_REVIEWER_ENABLED" "could not read it" required
    else
      report_switch "$OUT" repository
    fi
  elif grep -Fxq CI_CODE_REVIEWER_ENABLED <<<"$ORG_VAR_NAMES"; then
    gh_try api "repos/$REPO/actions/organization-variables" --jq '.variables[] | select(.name == "CI_CODE_REVIEWER_ENABLED") | .value'
    if (( RC != 0 )); then
      report UNKNOWN "variable CI_CODE_REVIEWER_ENABLED" "could not read the organization value" required
    else
      report_switch "$OUT" organization
    fi
  else
    report PASS "variable CI_CODE_REVIEWER_ENABLED" "unset: the reviewer is on by default"
  fi
  if grep -Fxq CLAUDE_REVIEW_ENABLED <<<"$VAR_NAMES"; then
    report WARN "old variable CLAUDE_REVIEW_ENABLED" "leftover from before the rename; delete it once CI_CODE_REVIEWER_ENABLED works"
  else
    report PASS "old variable CLAUDE_REVIEW_ENABLED" "not set"
  fi
fi

# ── the caller on the default branch ─────────────────────────────────────
# The caller is the workflow file with an uncommented `uses: ...claude-code-review.yml@REF` line. Its
# file name is free: list .github/workflows and read each file (the default name first).
CALLER=""
CALLER_NAME=""
CALLER_STATE=unknown   # present | absent | unknown
CALL_RE='^[[:space:]]*(-[[:space:]]+)?uses:[[:space:]]*[^[:space:]]*claude-code-review\.yml([@[:space:]]|$)'
# grep -v exits 1 when nothing is left (an empty or all-comment file): that is not a failure here.
strip_comments() { { grep -v '^[[:space:]]*#' <<<"$1" || true; } | sed 's/[[:space:]]#.*$//'; }
CALLER_ITEM="caller .github/workflows"
gh_try api "repos/$REPO" --jq .default_branch
if (( RC != 0 )) || [[ -z "$OUT" ]]; then
  report UNKNOWN "$CALLER_ITEM" "could not read the default branch" required
  BRANCH=""
else
  BRANCH="$OUT"
  gh_try api "repos/$REPO/contents/.github/workflows?ref=$BRANCH" --jq '.[].name'
  if (( RC != 0 )) && ! not_found; then
    report UNKNOWN "$CALLER_ITEM" "could not list the workflows" required
  else
    NAMES=""
    if (( RC == 0 )); then NAMES="$OUT"; fi
    ORDERED="$(grep -Fx "$DEFAULT_CALLER" <<<"$NAMES" || true)"$'\n'"$(grep -E '\.ya?ml$' <<<"$NAMES" | grep -Fvx "$DEFAULT_CALLER" || true)"
    READ_FAILED=0
    while IFS= read -r name; do
      [[ "$name" =~ ^[A-Za-z0-9_.-]+$ ]] || continue
      gh_try api "repos/$REPO/contents/.github/workflows/$name?ref=$BRANCH" --jq .content
      if (( RC != 0 )); then READ_FAILED=1; continue; fi
      body="$(base64 -d <<<"$OUT" 2>/dev/null || true)"
      if [[ -z "$body" ]]; then READ_FAILED=1; continue; fi
      if grep -Eq "$CALL_RE" <<<"$(strip_comments "$body")"; then
        CALLER="$body"; CALLER_NAME="$name"; break
      fi
    done <<<"$ORDERED"
    if [[ -n "$CALLER_NAME" ]]; then
      CALLER_STATE=present
      report PASS "$CALLER_ITEM/$CALLER_NAME" "on $BRANCH" required
    elif (( READ_FAILED )); then
      report UNKNOWN "$CALLER_ITEM" "could not read a workflow file" required
    else
      CALLER_STATE=absent
      report MISSING "$CALLER_ITEM" "no workflow on $BRANCH has a uses: ...claude-code-review.yml@REF line: merge the caller" required
    fi
  fi
fi

# Lines of the caller with comments removed, so a commented example is never read as the setting.
CODE="$(strip_comments "$CALLER")"
USES_REF="$(sed -nE 's/^[[:space:]]*(-[[:space:]]+)?uses:[[:space:]]*[^[:space:]]*claude-code-review\.yml@([^[:space:]]+).*$/\2/p' <<<"$CODE" | head -n1 || true)"
LOCAL_CALL=0
if [[ -z "$USES_REF" ]] && grep -Eq '^[[:space:]]*(-[[:space:]]+)?uses:[[:space:]]*\./[^[:space:]]*claude-code-review\.yml' <<<"$CODE"; then LOCAL_CALL=1; fi
TOOLING_REF="$(sed -nE 's/^[[:space:]]*tooling-ref:[[:space:]]*"?([^"[:space:]]+)"?.*$/\1/p' <<<"$CODE" | head -n1 || true)"

caller_item() { # ITEM  (the status when the caller itself is absent or unknown)
  case "$CALLER_STATE" in
    absent) report MISSING "$1" "no caller" required ;;
    *) report UNKNOWN "$1" "caller not read" required ;;
  esac
}
if [[ "$CALLER_STATE" != present ]]; then
  caller_item "uses ref equals tooling-ref"
  caller_item "ref pinned to a 40-hex commit SHA"
else
  if (( LOCAL_CALL )); then
    report INFO "uses ref equals tooling-ref" "local ./ call: no ref to pin"
    report INFO "ref pinned to a 40-hex commit SHA" "local ./ call: no ref to pin"
  elif [[ -z "$USES_REF" || -z "$TOOLING_REF" ]]; then
    report MISSING "uses ref equals tooling-ref" "the caller has no uses: ...claude-code-review.yml@REF or no tooling-ref" required
  elif [[ "$USES_REF" == "$TOOLING_REF" ]]; then
    report PASS "uses ref equals tooling-ref" "" required
  else
    report MISSING "uses ref equals tooling-ref" "the two differ: bump them together" required
  fi
  if (( LOCAL_CALL )); then
    :
  elif [[ "$USES_REF" =~ ^[0-9a-f]{40}$ && "$TOOLING_REF" =~ ^[0-9a-f]{40}$ ]]; then
    report PASS "ref pinned to a 40-hex commit SHA" "" required
  else
    report MISSING "ref pinned to a 40-hex commit SHA" "a branch or tag can move under you" required
  fi
fi

# ── agent prompts (a missing one falls back to the generic template: a warning, not a failure) ──
prompt_path() { # KEY DEFAULT: the caller's reviewer-agent / responder-agent input, else the default
  local v
  v="$(sed -nE "s/^[[:space:]]*$1:[[:space:]]*\"?([^\"[:space:]]+)\"?.*\$/\\1/p" <<<"$CODE" | head -n1 || true)"
  if [[ "$v" =~ ^[A-Za-z0-9._/-]+$ && "$v" != /* && "$v" != *..* ]]; then echo "$v"; else echo "$2"; fi
}
prompt_item() { # LABEL PATH
  if [[ -z "$BRANCH" ]]; then
    report UNKNOWN "$1 prompt" "default branch unknown"
    return
  fi
  gh_try api "repos/$REPO/contents/$2?ref=$BRANCH" --jq .path
  if (( RC == 0 )); then
    report PASS "$1 prompt $2" "on $BRANCH"
  elif not_found; then
    report WARN "$1 prompt $2" "not on $BRANCH: the generic template is used"
  else
    report UNKNOWN "$1 prompt $2" "could not read it"
  fi
}
prompt_item reviewer "$(prompt_path reviewer-agent "$DEFAULT_REVIEWER_PROMPT")"
prompt_item responder "$(prompt_path responder-agent "$DEFAULT_RESPONDER_PROMPT")"

# ── responder on or off ──────────────────────────────────────────────────
if [[ "$CALLER_STATE" != present ]]; then
  report UNKNOWN "responder (push-runs-on)" "caller not read"
elif grep -Eq '^[[:space:]]*push-runs-on:[[:space:]]*[^[:space:]]' <<<"$CODE"; then
  report INFO "responder (push-runs-on)" "ON: it can push commits to PR branches"
else
  report INFO "responder (push-runs-on)" "OFF: the reviewer only comments"
fi

# ── proof: a review by the reviewer App on a recent PR ───────────────────
gh_try api "repos/$REPO/pulls?state=all&per_page=10" --jq '.[].number'
if (( RC != 0 )); then
  report UNKNOWN "latest review by $REVIEWER_LOGIN" "could not list pull requests" required
else
  FOUND=""; LISTED=0; REVIEW_FAILED=0
  for n in $OUT; do
    LISTED=1
    gh_try api "repos/$REPO/pulls/$n/reviews?per_page=100" --jq ".[] | select(.user.login == \"$REVIEWER_LOGIN\") | .state"
    if (( RC != 0 )); then REVIEW_FAILED=1; break; fi
    if [[ -n "$OUT" ]]; then FOUND="$n"; break; fi
  done
  if [[ -n "$FOUND" ]]; then
    report PASS "latest review by $REVIEWER_LOGIN" "on PR #$FOUND" required
  elif (( REVIEW_FAILED )); then
    report UNKNOWN "latest review by $REVIEWER_LOGIN" "could not read the reviews of a pull request" required
  elif (( LISTED )); then
    report MISSING "latest review by $REVIEWER_LOGIN" "none on the last 10 pull requests: open a real PR" required
  else
    report MISSING "latest review by $REVIEWER_LOGIN" "the repository has no pull requests" required
  fi
fi

if (( FAILED )); then
  echo "Result: a required item is MISSING or UNKNOWN."
  exit 1
fi
echo "Result: every required item passed."
