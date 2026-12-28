#!/usr/bin/env bash
#
# A wizard walks a human through a manual procedure, step by step.
# Generated with the wizard skill; the library below is the stock one.
#
# Everything above the "STAGES" marker is the wizard library (the stock one, plus the secret-safety changes
# marked in set_secret and the shell-hygiene lines at the top). Author the per-step stages below the marker.

set -euo pipefail
# A pasted secret must never reach a trace, even if the caller ran `bash -x` or exported SHELLOPTS.
set +x
if (( BASH_VERSINFO[0] < 4 )); then
  echo "This wizard needs bash 4 or newer (macOS ships 3.2: brew install bash)." >&2
  exit 1
fi

# ──────────────────────────────────────────────────────────────────────────
# Wizard library: delightful, consistent UX, identical across every wizard.
# ──────────────────────────────────────────────────────────────────────────

if [[ -t 1 ]] && command -v tput >/dev/null 2>&1 && [[ "$(tput colors 2>/dev/null || echo 0)" -ge 8 ]]; then
  BOLD=$(tput bold); DIM=$(tput dim); RESET=$(tput sgr0)
  BLUE=$(tput setaf 4); GREEN=$(tput setaf 2); YELLOW=$(tput setaf 3); RED=$(tput setaf 1)
else
  BOLD=""; DIM=""; RESET=""; BLUE=""; GREEN=""; YELLOW=""; RED=""
fi

# Author sets this at the top of the stages section.
TOTAL_STAGES=0

_STAGE_INDEX=0
ENV_FILE="${ENV_FILE:-.env}"
WRITTEN_ENV=()    # KEYs written to ENV_FILE this run
WRITTEN_SECRET=() # secret NAMEs set this run
SKIPPED=()        # things we couldn't do (e.g. gh missing)
SECRETS_FAILED=0

# _clear wipes the terminal so only the current step is on screen. No-op when
# output isn't a terminal, so piped logs stay readable.
_clear() {
  [[ -t 1 ]] || return 0
  if command -v tput >/dev/null 2>&1; then tput clear; else printf '\033[2J\033[3J\033[H'; fi
}

# banner "Title" shows the opening frame: what this wizard does.
banner() {
  _clear
  printf '\n%s%s  %s%s\n' "$BOLD" "$BLUE" "$1" "$RESET"
  printf '%s  %s stages%s\n\n' "$DIM" "$TOTAL_STAGES" "$RESET"
  printf '%s  You drive the browser; this wizard tells you exactly what to do and\n' "$DIM"
  printf '  captures the values you copy back. Stop any time with Ctrl-C and re-run\n'
  printf '  later, since it remembers values already saved.%s\n' "$RESET"
  pause "Ready to start?"
}

# stage "Name" clears the screen, then announces a stage and shows progress.
# Clearing keeps only the current step on screen.
stage() {
  _clear
  _STAGE_INDEX=$((_STAGE_INDEX + 1))
  printf '\n%s%s▸ Stage %s/%s · %s%s\n' \
    "$BOLD" "$BLUE" "$_STAGE_INDEX" "$TOTAL_STAGES" "$1" "$RESET"
}

# say "..." prints a plain instruction line.
say()  { printf '  %s\n' "$1"; }
# step "..." is a numbered-feeling action the human takes in the browser.
step() { printf '  %s•%s %s\n' "$BLUE" "$RESET" "$1"; }
note() { printf '  %s%s%s\n' "$DIM" "$1" "$RESET"; }
warn() { printf '  %s⚠ %s%s\n' "$YELLOW" "$1" "$RESET"; }

# open_url URL opens it in the human's browser, cross-platform incl. WSL.
open_url() {
  local url="$1"
  printf '  %s↗ opening%s %s\n' "$GREEN" "$RESET" "$url"
  { if   command -v wslview     >/dev/null 2>&1; then wslview "$url"
    elif command -v explorer.exe >/dev/null 2>&1; then explorer.exe "$url"
    elif command -v xdg-open    >/dev/null 2>&1; then xdg-open "$url"
    elif command -v open        >/dev/null 2>&1; then open "$url"
    else warn "couldn't open a browser; visit it manually: $url"; fi
  } >/dev/null 2>&1 || warn "couldn't open a browser, so visit it manually: $url"
}

# pause "msg" waits for the human to confirm they've done the manual part.
pause() {
  printf '  %s%s%s ' "$DIM" "${1:-Press Enter to continue}" "$RESET"
  read -r _ || true
}

# confirm "question" is a y/N gate; returns success on yes.
confirm() {
  local reply=""
  printf '  %s? %s [y/N] ' "$YELLOW" "$1"
  read -r reply || true
  [[ "$reply" =~ ^[Yy] ]]
}

# _existing KEY: current value of KEY in ENV_FILE, if any.
_existing() {
  [[ -f "$ENV_FILE" ]] || return 1
  local line; line=$(grep -E "^${1}=" "$ENV_FILE" | tail -n1) || return 1
  printf '%s' "${line#*=}"
}

# ask KEY "Prompt" reads a value into $KEY. Offers the existing .env value as
# a default on re-runs (Enter keeps it). Visible input (non-secret).
ask() {
  local key="$1" prompt="$2" current input
  current=$(_existing "$key" || true)
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[Enter keeps current]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  read -r input || true
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

# ask_secret KEY "Prompt" is like ask, but input is hidden.
ask_secret() {
  local key="$1" prompt="$2" current input
  current=$(_existing "$key" || true)
  if [[ -n "$current" ]]; then
    printf '  %s%s%s %s[Enter keeps current]%s ' "$BOLD" "$prompt" "$RESET" "$DIM" "$RESET"
  else
    printf '  %s%s%s ' "$BOLD" "$prompt" "$RESET"
  fi
  read -rs input || true
  printf '\n'
  [[ -z "$input" && -n "$current" ]] && input="$current"
  printf -v "$key" '%s' "$input"
}

# write_env KEY VALUE upserts KEY=VALUE into ENV_FILE (creates it; replaces
# any existing line). Idempotent.
write_env() {
  local key="$1" value="$2" tmp
  touch "$ENV_FILE"
  tmp=$(mktemp)
  grep -vE "^${key}=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" "$ENV_FILE"
  WRITTEN_ENV+=("$key")
  printf '  %s✓ wrote%s %s → %s\n' "$GREEN" "$RESET" "$key" "$ENV_FILE"
}

# set_secret NAME VALUE sets a GitHub Actions repo secret via gh. Falls back
# to a warning (and records it) if gh is unavailable or unauthenticated.
set_secret() {
  local name="$1" value="$2" err
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    # gh's error text never contains the value (it arrives on stdin), so it is safe to show.
    if err=$(printf '%s' "$value" | gh secret set "$name" 2>&1 >/dev/null); then
      WRITTEN_SECRET+=("$name")
      printf '  %s✓ set%s GitHub secret %s\n' "$GREEN" "$RESET" "$name"
      return
    fi
    warn "gh could not set $name: ${err:-no message}"
  else
    warn "gh is not ready, so $name was not set"
  fi
  SKIPPED+=("GitHub secret $name (set it manually: gh secret set $name)")
  SECRETS_FAILED=1
}

# set_var NAME VALUE sets a GitHub Actions repo variable (non-secret).
set_var() {
  local name="$1" value="$2"
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    if gh variable set "$name" --body "$value" >/dev/null 2>&1; then
      printf '  %s✓ set%s GitHub variable %s\n' "$GREEN" "$RESET" "$name"
      return
    fi
  fi
  SKIPPED+=("GitHub variable $name")
  warn "skipped GitHub variable $name, gh not ready; set it later"
  return 1
}

# finish clears, then shows a closing summary of everything configured.
finish() {
  _clear
  printf '\n%s%s  ✓ Setup complete%s\n' "$BOLD" "$GREEN" "$RESET"
  (( ${#WRITTEN_ENV[@]} ))    && note "wrote ${#WRITTEN_ENV[@]} value(s) to $ENV_FILE: ${WRITTEN_ENV[*]}"
  (( ${#WRITTEN_SECRET[@]} )) && note "set ${#WRITTEN_SECRET[@]} GitHub secret(s): ${WRITTEN_SECRET[*]}"
  if (( ${#SKIPPED[@]} )); then
    printf '\n'; warn "still to do by hand:"
    for s in "${SKIPPED[@]}"; do note "  - $s"; done
  fi
  printf '\n'
}


# ──────────────────────────────────────────────────────────────────────────
# STAGES: onboard a repository onto the reusable Claude code-review loop.
# Every name below must match .github/workflows/claude-code-review.yml and
# examples/caller.yml; tests/test_onboard_wizard.py fails if they drift.
# Nothing here is specific to one person or host: every coordinate is asked.
# ──────────────────────────────────────────────────────────────────────────

TOTAL_STAGES=7

# Nothing in this wizard is persisted to a dotenv file: the only secrets it handles go straight to
# `gh secret set` over stdin, and the rest are answers it re-asks on a re-run.
ENV_FILE=/dev/null
# `gh` reads the target repository from GH_REPO, so no command depends on the current directory.
unset GH_REPO

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXAMPLES_DIR="$SCRIPT_DIR/../examples"
WORKFLOW_REPO="datacrew-space/ci-workflows"

# Placeholders in examples/caller.yml, replaced from the answers.
PH_SHA='<COMMIT_SHA>'
# The Infisical coordinates are repository variables the caller reads (vars.INFISICAL_*), not literals.
# PH_SLUG is the line after which the optional inputs are added.
PH_SLUG='infisical-project-slug: ${{ vars.INFISICAL_PROJECT_SLUG }}'

APPS=(ci-code-reviewer ci-review-responder ci-review-orchestrator)
# The workflow matches the responder's bot login and uses its numeric id as the commit author, so
# both are inputs of the caller. Defaults are the workflow's own; GitHub App names are unique on
# GitHub, so an owner other than the default one registers their own App and enters it here.
DEFAULT_RESPONDER_LOGIN="ci-review-responder"
DEFAULT_RESPONDER_ID="355840606"
CLAUDE_TOKEN_SECRET="CLAUDE_CODE_OAUTH_TOKEN"
VARIABLE_NAME="CI_CODE_REVIEWER_ENABLED"

# The exact permission set each App must be granted. An installation token can only be narrowed from
# the App's own grant, so each list is the union over the tokens the workflow mints with that App.
app_perms() {
  case "$1" in
    ci-code-reviewer)        echo "contents:read pull-requests:write issues:read checks:read actions:read statuses:read" ;;
    ci-review-responder)     echo "contents:write pull-requests:write issues:write checks:read actions:read statuses:read" ;;
    ci-review-orchestrator)  echo "statuses:write pull-requests:write issues:write contents:write" ;;
    *) return 1 ;;
  esac
}

app_role() {
  case "$1" in
    ci-code-reviewer)        echo "posts the review" ;;
    ci-review-responder)     echo "answers the review and pushes small fixes to the PR branch" ;;
    ci-review-orchestrator)  echo "owns the review-verdict status, the loop comment and the needs-human label" ;;
  esac
}

app_prefix() { local p="${1^^}"; echo "${p//-/_}"; }

perm_label() {
  case "$1" in
    contents) echo "Contents" ;;
    pull-requests) echo "Pull requests" ;;
    issues) echo "Issues" ;;
    checks) echo "Checks" ;;
    actions) echo "Actions" ;;
    statuses) echo "Commit statuses" ;;
    *) echo "$1" ;;
  esac
}

# need KEY "Prompt" REGEX "what is valid": ask until the answer matches REGEX.
need() {
  local key="$1" prompt="$2" re="$3" hint="$4" tries=0
  while :; do
    ask "$key" "$prompt"
    if [[ "${!key}" =~ $re ]]; then return 0; fi
    warn "not valid. Expected: $hint"
    # Input that ended (closed stdin) would otherwise loop here forever.
    (( ++tries < 20 )) || { warn "too many invalid answers, stopping."; exit 1; }
  done
}

# need_secret KEY "Prompt": hidden entry, re-asked until non-empty. Never echoed.
need_secret() {
  local key="$1" prompt="$2" tries=0
  while :; do
    ask_secret "$key" "$prompt"
    if [[ -n "${!key}" ]]; then return 0; fi
    warn "empty. Paste the value (it is hidden as you type)."
    (( ++tries < 20 )) || { warn "too many empty answers, stopping."; exit 1; }
  done
}

# app_stage NAME: create one GitHub App and install it on the target repository.
app_stage() {
  local app="$1" perm name access appname="$1"
  [[ "$app" == ci-review-responder ]] && appname="$RESPONDER_LOGIN"
  say ""
  say "App $appname $(app_role "$app")."
  if [[ "$GH_OWNER_KIND" == org ]]; then
    open_url "https://github.com/organizations/${REPO_OWNER}/settings/apps/new"
  else
    open_url "https://github.com/settings/apps/new"
  fi
  if [[ "$app" == ci-review-responder ]]; then
    step "GitHub App name: exactly '$appname' (the caller's responder-bot-login input is set to it)."
  else
    step "GitHub App name: any unique name, for example '$app'. The workflow does not match it."
  fi
  note "App names are unique across GitHub. If taken, pick another and re-run (the responder name is asked in stage 2)."
  step "Homepage URL: any URL, for example the target repository's page."
  step "Webhook: untick 'Active'. Leave every account and organization permission at 'No access'."
  step "Repository permissions: set exactly these, and nothing else:"
  for perm in $(app_perms "$app"); do
    name="${perm%%:*}"; access="${perm##*:}"
    if [[ "$access" == write ]]; then access="Read and write"; else access="Read-only"; fi
    printf '      %s%-16s%s %s\n' "$BOLD" "$(perm_label "$name")" "$RESET" "$access"
  done
  step "Where can this App be installed: 'Only on this account'. Click 'Create GitHub App'."
  step "On the App's settings page, copy the 'App ID' (a number, shown near the top)."
  step "Scroll to 'Private keys' → 'Generate a private key'. A .pem file downloads."
  step "Left sidebar → 'Install App' → install on the account that owns ${REPO}, that repository only."
  warn "Keep the App ID and the .pem handy: stage 4 checks they are in your secret store."
  note "This wizard never reads the .pem. After storing it, delete the downloaded copy."
  pause "App $appname created, key generated and installed? Press Enter."
}

# secret_exists NAME: does the target repository already have an Actions secret of this name?
# Returns 0 when it exists or when that cannot be told (gh failed): the caller then asks, never overwrites quietly.
secret_exists() {
  local names
  names="$(gh secret list --json name --jq '.[].name' 2>/dev/null)" || return 0
  grep -Fxq "$1" <<<"$names"
}

# render_caller prints examples/caller.yml filled from the answers. The wizard and batch mode share it.
# Plain parameter expansion, not sed: the answers are validated before this runs and need no escaping.
shopt -u patsub_replacement 2>/dev/null || true
render_caller() {
  local _caller _slug_block
  _caller="$(<"$EXAMPLES_DIR/caller.yml")"
  _slug_block="$PH_SLUG"
  [[ "$INFISICAL_ENV_SLUG" != prod ]] && _slug_block+=$'\n      infisical-env-slug: '"$INFISICAL_ENV_SLUG"
  [[ "$INFISICAL_CLAUDE_PATH" != /claude ]] && _slug_block+=$'\n      infisical-claude-path: '"$INFISICAL_CLAUDE_PATH"
  [[ "$INFISICAL_GITHUB_PATH" != /github ]] && _slug_block+=$'\n      infisical-github-path: '"$INFISICAL_GITHUB_PATH"
  if [[ "$RESPONDER_LOGIN" != "$DEFAULT_RESPONDER_LOGIN" ]]; then
    _slug_block+=$'\n      responder-bot-login: '"$RESPONDER_LOGIN"
    _slug_block+=$'\n      responder-bot-id: "'"$RESPONDER_ID"'"'
    # the example's concurrency group names the default responder; follow the input
    _caller="${_caller//"$DEFAULT_RESPONDER_LOGIN[bot]"/$RESPONDER_LOGIN[bot]}"
  fi
  _caller="${_caller//"$PH_SHA"/$COMMIT_SHA}"
  _caller="${_caller//"$PH_SLUG"/$_slug_block}"
  printf '%s' "$_caller"
}

# ── batch mode ───────────────────────────────────────────────────────────
# onboard-review-loop.sh --batch ANSWERS_FILE [--overwrite] CHECKOUT...
# Writes the caller and the two agent prompts into each checkout from one answers file, without the
# wizard's questions. It handles no secret at all, so the repository secrets and the enable variable
# stay with the interactive wizard. It never touches a remote and never records anything in a
# checkout's history: you review the files and open the PR yourself.
BATCH_USAGE="usage: $(basename "$0") [--batch ANSWERS_FILE [--overwrite] CHECKOUT...]"

# Answers a batch file may carry. Anything else is refused, so a secret pasted into the file is
# never kept or printed.
BATCH_KEYS=" INFISICAL_DOMAIN INFISICAL_PROJECT_SLUG INFISICAL_ENV_SLUG INFISICAL_CLAUDE_PATH INFISICAL_GITHUB_PATH RESPONDER_LOGIN RESPONDER_ID COMMIT_SHA "

batch_die() { warn "$1"; exit 1; }

# batch_check KEY VALUE REGEX HINT: stop when an answer is malformed.
batch_check() {
  [[ "$2" =~ $3 ]] || batch_die "answer $1 is not valid. Expected: $4"
}

# batch_read ANSWERS_FILE: load KEY=VALUE lines (blank lines and # comments allowed) and validate them.
batch_read() {
  local file="$1" line key value n=0
  [[ -f "$file" ]] || batch_die "answers file not found: $file"
  # An answer missing from the file must be missing, not whatever the environment happens to hold.
  # shellcheck disable=SC2086
  unset $BATCH_KEYS
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    line="${line%$'\r'}"
    (( n == 1 )) && line="${line#$'\xef\xbb\xbf'}"  # a UTF-8 byte order mark from a Windows editor
    [[ -z "${line//[[:space:]]/}" || "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" =~ ^([A-Z_]+)=(.*)$ ]] || batch_die "answers file line $n is not KEY=VALUE (its content is not shown)."
    key="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
    [[ "$BATCH_KEYS" == *" $key "* ]] || batch_die "answers file line $n is not an allowed answer (its content is not shown). This mode takes no secrets; allowed keys:${BATCH_KEYS% }."
    printf -v "$key" '%s' "$value"
  done < "$file"
  [[ -n "${INFISICAL_DOMAIN:-}" ]] || batch_die "answers file needs INFISICAL_DOMAIN."
  [[ -n "${INFISICAL_PROJECT_SLUG:-}" ]] || batch_die "answers file needs INFISICAL_PROJECT_SLUG."
  [[ -n "${COMMIT_SHA:-}" ]] || batch_die "answers file needs COMMIT_SHA."
  INFISICAL_ENV_SLUG="${INFISICAL_ENV_SLUG:-prod}"
  INFISICAL_CLAUDE_PATH="${INFISICAL_CLAUDE_PATH:-/claude}"
  INFISICAL_GITHUB_PATH="${INFISICAL_GITHUB_PATH:-/github}"
  RESPONDER_LOGIN="${RESPONDER_LOGIN:-$DEFAULT_RESPONDER_LOGIN}"
  batch_check INFISICAL_DOMAIN "$INFISICAL_DOMAIN" '^https://[A-Za-z0-9._:/-]+$' "an https:// URL with no spaces"
  batch_check INFISICAL_PROJECT_SLUG "$INFISICAL_PROJECT_SLUG" '^[A-Za-z0-9._-]+$' "letters, digits, . _ -"
  batch_check INFISICAL_ENV_SLUG "$INFISICAL_ENV_SLUG" '^[A-Za-z0-9._-]+$' "letters, digits, . _ -"
  batch_check INFISICAL_CLAUDE_PATH "$INFISICAL_CLAUDE_PATH" '^[A-Za-z0-9._/-]+$' "a folder like /claude"
  batch_check INFISICAL_GITHUB_PATH "$INFISICAL_GITHUB_PATH" '^[A-Za-z0-9._/-]+$' "a folder like /github"
  batch_check RESPONDER_LOGIN "$RESPONDER_LOGIN" '^[A-Za-z0-9-]+$' "a GitHub App name like ci-review-responder"
  batch_check COMMIT_SHA "$COMMIT_SHA" '^[0-9a-f]{40}$' "a full 40-character lowercase hex SHA"
}

# batch_put DEST SRC: copy SRC to DEST unless DEST exists and --overwrite was not given.
batch_put() {
  local dest="$1" src="$2"
  if [[ -e "$dest" && -z "$BATCH_OVERWRITE" ]]; then
    BATCH_KEPT=$((BATCH_KEPT + 1))
    warn "$dest exists, left as it was (pass --overwrite to replace it)."
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  cp "$src" "$dest"
  printf '  %s✓ wrote%s %s\n' "$GREEN" "$RESET" "$dest"
}

batch_main() {
  local answers="" dir _tmp
  local -a checkouts=()
  BATCH_OVERWRITE=""
  BATCH_KEPT=0
  while (( $# )); do
    case "$1" in
      --overwrite) BATCH_OVERWRITE=1 ;;
      -*) warn "unknown option: $1"; warn "$BATCH_USAGE"; exit 2 ;;
      *) if [[ -z "$answers" ]]; then answers="$1"; else checkouts+=("$1"); fi ;;
    esac
    shift
  done
  [[ -n "$answers" && ${#checkouts[@]} -gt 0 ]] || { warn "$BATCH_USAGE"; exit 2; }
  [[ -f "$EXAMPLES_DIR/caller.yml" ]] || batch_die "examples/caller.yml not found next to this script. Run it from a checkout of $WORKFLOW_REPO."

  # Read the answers, and check every checkout, before writing anything.
  batch_read "$answers"
  if [[ -z "${RESPONDER_ID:-}" ]]; then
    if [[ "$RESPONDER_LOGIN" == "$DEFAULT_RESPONDER_LOGIN" ]]; then
      RESPONDER_ID="$DEFAULT_RESPONDER_ID"
    elif command -v gh >/dev/null 2>&1; then
      RESPONDER_ID="$(gh api "users/${RESPONDER_LOGIN}%5Bbot%5D" --jq .id 2>/dev/null || true)"
    fi
  fi
  batch_check RESPONDER_ID "${RESPONDER_ID:-}" '^[0-9]+$' "digits only. Set RESPONDER_ID in the answers file when the bot id cannot be looked up"
  for dir in "${checkouts[@]}"; do
    dir="${dir/#\~/$HOME}"
    [[ -e "$dir/.git" ]] || batch_die "$dir is not a git checkout. Nothing was written."
  done

  _tmp="$(mktemp)"
  trap 'rm -f "$_tmp"' EXIT
  printf '%s\n' "$(render_caller)" > "$_tmp"
  for dir in "${checkouts[@]}"; do
    dir="${dir/#\~/$HOME}"
    say "$dir"
    batch_put "$dir/.github/workflows/claude-code-review.yml" "$_tmp"
    batch_put "$dir/.agents/agents/code-reviewer.md" "$EXAMPLES_DIR/code-reviewer.md"
    batch_put "$dir/.agents/agents/review-responder.md" "$EXAMPLES_DIR/review-responder.md"
  done
  printf '\n'
  note "Wrote files only. Nothing was sent to GitHub: no secret, no variable, no commit, no push."
  note "The caller reads the Infisical coordinates from repository variables. Set them in each repository before"
  note "merging the caller, because the reviewer is on by default once it is merged:"
  note "  gh variable set INFISICAL_DOMAIN --body '$INFISICAL_DOMAIN' --repo OWNER/NAME"
  note "  gh variable set INFISICAL_PROJECT_SLUG --body '$INFISICAL_PROJECT_SLUG' --repo OWNER/NAME"
  note "In each checkout: edit the two prompts, review the caller, then open a PR. Set the repository secrets"
  note "with the interactive wizard (no arguments), once per repository. Merge the caller only after that."
  if (( BATCH_KEPT )); then
    warn "$BATCH_KEPT existing file(s) were left as they were."
    exit 1
  fi
  exit 0
}

if (( $# )); then
  case "$1" in
    --batch) shift; batch_main "$@" ;;
    -h|--help) echo "$BATCH_USAGE"; exit 0 ;;
    *) warn "$BATCH_USAGE"; exit 2 ;;
  esac
fi

banner "Claude code-review loop: onboard a repository"

# ── 1: prerequisites ─────────────────────────────────────────────────────
stage "Prerequisites and target repository"
if ! command -v gh >/dev/null 2>&1; then
  warn "the GitHub CLI (gh) is required: https://cli.github.com"
  exit 1
fi
if ! gh auth status >/dev/null 2>&1; then
  warn "gh is not authenticated. Run: gh auth login   (then re-run this wizard)"
  exit 1
fi
say "gh is authenticated. You need admin rights on the repository: secrets and variables need them."
need REPO "Target repository (OWNER/NAME):" '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$' "OWNER/NAME"
REPO_OWNER="${REPO%%/*}"
export GH_REPO="$REPO"
if ! gh repo view "$REPO" >/dev/null 2>&1; then
  warn "gh cannot see $REPO with the current login. Check the name and 'gh auth status'."
  exit 1
fi
if [[ "$(gh repo view "$REPO" --json viewerPermission --jq .viewerPermission 2>/dev/null || true)" != ADMIN ]]; then
  warn "your login is not an admin of $REPO: setting secrets and variables will fail."
  confirm "Continue anyway?" || exit 1
fi
GH_OWNER_KIND=user
if [[ "$(gh api "users/$REPO_OWNER" --jq .type 2>/dev/null || true)" == Organization ]]; then
  GH_OWNER_KIND=org
fi
say "target: $REPO ($GH_OWNER_KIND-owned)"
if [[ ! -f "$EXAMPLES_DIR/caller.yml" ]]; then
  warn "examples/caller.yml not found next to this script. Run it from a checkout of $WORKFLOW_REPO."
  exit 1
fi
note "Status: the review loop has run live in this repository, but this wizard has not been run against a live repository. Try it on a test repository first."
pause "Continue?"

# ── 2: secret store coordinates ──────────────────────────────────────────
stage "Secret store (Infisical) coordinates"
say "The workflow fetches each secret from Infisical at run time. The URL and project slug become repository variables"
say "(INFISICAL_DOMAIN, INFISICAL_PROJECT_SLUG) that the caller reads; the rest go in the caller."
need INFISICAL_DOMAIN "Infisical base URL (https://...):" '^https://[A-Za-z0-9._:/-]+$' "an https:// URL with no spaces"
need INFISICAL_PROJECT_SLUG "Infisical project slug:" '^[A-Za-z0-9._-]+$' "letters, digits, . _ -"
need INFISICAL_ENV_SLUG "Environment slug (Enter for the default, prod):" '^[A-Za-z0-9._-]*$' "letters, digits, . _ -"
INFISICAL_ENV_SLUG="${INFISICAL_ENV_SLUG:-prod}"
need INFISICAL_CLAUDE_PATH "Folder for the Claude token (Enter for /claude):" '^[A-Za-z0-9._/-]*$' "a folder like /claude"
INFISICAL_CLAUDE_PATH="${INFISICAL_CLAUDE_PATH:-/claude}"
need INFISICAL_GITHUB_PATH "Folder for the three Apps (Enter for /github):" '^[A-Za-z0-9._/-]*$' "a folder like /github"
INFISICAL_GITHUB_PATH="${INFISICAL_GITHUB_PATH:-/github}"
note "The default responder App ($DEFAULT_RESPONDER_LOGIN) belongs to one owner: GitHub App names are unique, so"
note "anyone else must register their own App and enter its name here."
need RESPONDER_LOGIN "Responder App login, without [bot] (Enter for $DEFAULT_RESPONDER_LOGIN):" '^[A-Za-z0-9-]*$' "a GitHub App name like ci-review-responder"
RESPONDER_LOGIN="${RESPONDER_LOGIN:-$DEFAULT_RESPONDER_LOGIN}"

# ── 3: the three GitHub Apps ─────────────────────────────────────────────
stage "GitHub Apps"
say "The loop uses three GitHub Apps: a reviewer, a responder and an orchestrator."
if confirm "Are all three already installed on $REPO (for example installed on all your repositories)?"; then
  note "Skipping App creation. Stage 4 only checks that their credentials are in the secret store."
else
  for _app in "${APPS[@]}"; do
    app_stage "$_app"
  done
fi
# The bot account of an App exists only once the App does, so its id is looked up here, not earlier.
RESPONDER_ID="$DEFAULT_RESPONDER_ID"
if [[ "$RESPONDER_LOGIN" != "$DEFAULT_RESPONDER_LOGIN" ]]; then
  RESPONDER_ID="$(gh api "users/${RESPONDER_LOGIN}%5Bbot%5D" --jq .id 2>/dev/null || true)"
  if [[ ! "$RESPONDER_ID" =~ ^[0-9]+$ ]]; then
    note "Could not look up the bot id. Find it with: gh api users/${RESPONDER_LOGIN}%5Bbot%5D --jq .id"
    need RESPONDER_ID "Responder bot user id (digits):" '^[0-9]+$' "digits only"
  fi
fi

# ── 4: store keys and the Claude token ───────────────────────────────────
stage "App credentials and the Claude token in the secret store"
open_url "$INFISICAL_DOMAIN"
say "In project '$INFISICAL_PROJECT_SLUG', environment '$INFISICAL_ENV_SLUG', these secrets must exist."
say "Create any that are missing; paste each value into Infisical yourself, this wizard never sees them."
printf '\n  %sFolder %s%s\n' "$BOLD" "$INFISICAL_GITHUB_PATH" "$RESET"
for _app in "${APPS[@]}"; do
  _p="$(app_prefix "$_app")"
  step "${_p}_APP_ID           the App ID number"
  step "${_p}_PRIVATE_KEY      the full contents of the .pem file, BEGIN and END lines included"
done
printf '\n  %sFolder %s%s\n' "$BOLD" "$INFISICAL_CLAUDE_PATH" "$RESET"
step "$CLAUDE_TOKEN_SECRET     run 'claude setup-token' in a terminal and paste what it prints"
note "Create the folders first if they do not exist. Names are case-sensitive and must match exactly."
pause "All seven secrets exist? Press Enter."

# ── 5: machine identity, repo secrets ────────────────────────────────────
stage "Machine identity, repository secrets and variables"
say "CI authenticates to Infisical with a machine identity (Universal Auth). Labels vary by version."
step "Organization → Access Control → Identities (or Machine Identities) → Create identity."
step "Add 'Universal Auth' as its authentication method. If it offers an IP allowlist, narrow it."
step "Add the identity to project '$INFISICAL_PROJECT_SLUG' with a role that can READ secrets in"
step "  environment '$INFISICAL_ENV_SLUG', folders $INFISICAL_GITHUB_PATH and $INFISICAL_CLAUDE_PATH only."
step "On the identity's Universal Auth page: copy the Client ID, then 'Add client secret' and copy it."
note "Both values are hidden as you paste, and go to GitHub over stdin. They are not written to disk."
need_secret INFISICAL_CLIENT_ID "Paste the Client ID:"
need_secret INFISICAL_CLIENT_SECRET "Paste the Client Secret:"
_overwrite_ok=1
if secret_exists INFISICAL_CLIENT_ID || secret_exists INFISICAL_CLIENT_SECRET; then
  warn "$REPO already has INFISICAL_CLIENT_ID and/or INFISICAL_CLIENT_SECRET. Other workflows may use them."
  warn "Overwriting them points those workflows at the new identity, which can read only the folders above."
  confirm "Overwrite the existing secrets?" || _overwrite_ok=0
fi
if (( _overwrite_ok )); then
  set_secret INFISICAL_CLIENT_ID "$INFISICAL_CLIENT_ID"
  set_secret INFISICAL_CLIENT_SECRET "$INFISICAL_CLIENT_SECRET"
else
  SKIPPED+=("INFISICAL_CLIENT_ID and INFISICAL_CLIENT_SECRET left as they were: confirm the existing identity can read $INFISICAL_GITHUB_PATH and $INFISICAL_CLAUDE_PATH")
  SECRETS_FAILED=1
fi
unset INFISICAL_CLIENT_ID INFISICAL_CLIENT_SECRET

# The coordinates are not secret: they are repository variables, as the mention caller reads them, so
# changing the host is a variable change and not a PR in every repository. Set before the
# caller is merged (stage 7). A value that differs from an existing one is asked about, because other
# workflows in the repository read the same variables.
# set_coordinate NAME VALUE: set the repository variable unless it holds another value and the answer is no.
set_coordinate() {
  local name="$1" value="$2" current
  current="$(gh api "repos/$REPO/actions/variables/$name" --jq .value 2>/dev/null || true)"
  if [[ -n "$current" && "$current" != "$value" ]]; then
    warn "$REPO already has variable $name set to another value. Other workflows may read it."
    if ! confirm "Overwrite $name?"; then
      SKIPPED+=("Variable $name left as it was: the caller reads it, so check it holds the right value")
      return 0
    fi
  fi
  set_var "$name" "$value" || COORDS_FAILED=1
}
COORDS_FAILED=0
set_coordinate INFISICAL_DOMAIN "$INFISICAL_DOMAIN"
set_coordinate INFISICAL_PROJECT_SLUG "$INFISICAL_PROJECT_SLUG"

# ── 6: caller workflow and agent prompts ─────────────────────────────────
stage "Caller workflow and agent prompts"
say "These go into a checkout of $REPO. Commit them on a branch and open a PR; do not push to main."
need TARGET_DIR "Path to a local checkout of $REPO:" '^.+$' "a directory"
TARGET_DIR="${TARGET_DIR/#\~/$HOME}"
if [[ ! -e "$TARGET_DIR/.git" ]]; then
  warn "$TARGET_DIR is not a git checkout."
  exit 1
fi
say "Pin the workflow and the tooling to one commit SHA of $WORKFLOW_REPO (a release, or its main tip):"
note "  git ls-remote https://github.com/$WORKFLOW_REPO refs/heads/main"
need COMMIT_SHA "Commit SHA (40 hex characters):" '^[0-9a-f]{40}$' "a full 40-character lowercase hex SHA"

_caller="$(render_caller)"

_dest_caller="$TARGET_DIR/.github/workflows/claude-code-review.yml"
_dest_agents="$TARGET_DIR/.agents/agents"
# _write_file DEST SRC (a file). Refuses to overwrite without a yes.
_write_file() {
  local dest="$1" src="$2"
  if [[ -e "$dest" ]] && ! confirm "$dest exists. Overwrite?"; then
    SKIPPED+=("$dest left as it was")
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  cp "$src" "$dest"
  printf '  %s✓ wrote%s %s\n' "$GREEN" "$RESET" "$dest"
}
# Through a file, not a pipe: a pipe would feed the YAML to confirm's `read` and hide SKIPPED.
_caller_tmp="$(mktemp)"
trap 'rm -f "$_caller_tmp"' EXIT
printf '%s\n' "$_caller" > "$_caller_tmp"
_write_file "$_dest_caller" "$_caller_tmp"
_write_file "$_dest_agents/code-reviewer.md" "$EXAMPLES_DIR/code-reviewer.md"
_write_file "$_dest_agents/review-responder.md" "$EXAMPLES_DIR/review-responder.md"
if grep -qE '<COMMIT_SHA>|<https://|<your-' "$_dest_caller" 2>/dev/null; then
  warn "placeholders remain in $_dest_caller. Fix them before merging."
fi
step "Edit the two prompts: replace the 'Hard violations' rules with this repository's own."
note "The sections marked 'CI contract' are read by the workflow; keep them."
note "The responder only runs if the caller sets push-runs-on (a runner label different from runs-on)."
pause "Prompts edited, caller reviewed? Press Enter."

# ── 7: before you merge ──────────────────────────────────────────────────
# The reviewer is on by default once the caller exists on the default branch, so this stage sets no
# variable. It makes the order explicit and offers to remove an old 'false'.
stage "Before you merge the caller"
say "The reviewer is on by default once the caller is merged; $VARIABLE_NAME=false turns it off."
say "The secrets and variables come first (stage 5); merge the caller after them, never before."
note "Merge the caller workflow to the default branch through a normal PR for it to take effect."
if (( SECRETS_FAILED || COORDS_FAILED )); then
  warn "A repository secret or variable was not set, so the loop would fail on its first run. Do not merge the caller yet."
  SKIPPED+=("Do not merge the caller until the missing secrets and variables are set (see above); a run with an empty one fails")
fi
_switch="$(gh api "repos/$REPO/actions/variables/$VARIABLE_NAME" --jq .value 2>/dev/null || true)"
if [[ "$_switch" == false ]]; then
  warn "$REPO has $VARIABLE_NAME=false, so the reviewer stays off."
  if confirm "Delete $VARIABLE_NAME so the reviewer is on?"; then
    gh variable delete "$VARIABLE_NAME" >/dev/null 2>&1 \
      && printf '  %s✓ deleted%s GitHub variable %s\n' "$GREEN" "$RESET" "$VARIABLE_NAME" \
      || SKIPPED+=("Variable $VARIABLE_NAME not deleted: gh variable delete $VARIABLE_NAME --repo $REPO")
  else
    SKIPPED+=("Variable $VARIABLE_NAME is false: the reviewer stays off (gh variable delete $VARIABLE_NAME --repo $REPO to turn it on)")
  fi
fi

finish
printf '  %sRollback%s  turn the loop off at any time by setting the variable to false:\n' "$BOLD" "$RESET"
printf '      gh variable set %s --body false --repo %s\n' "$VARIABLE_NAME" "$REPO"
note "The Apps and secrets can stay; with the variable false the caller job is skipped."
printf '\n'
