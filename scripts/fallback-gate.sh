#!/usr/bin/env bash
# The fallback health gate, extracted so both copies in claude-code-review.yml run one implementation
# and so the states below can be tested against a stub `curl` outside a run.
#
# The gate answers one question: is the fallback endpoint worth trying? It probes `GET /v1/models` and
# decides per HTTP state, because `curl -f` collapses four different situations into one exit code and
# the workflow then skips a fallback that was only missing a credential.
#
#   no URL configured      skip, reason=no-url           (the caller left fallback-base-url empty)
#   000 / connection fail  skip, reason=unreachable      (host down, DNS, timeout, refused)
#   401 / 403              ready only when a bearer token is configured, else skip,
#                          reason=unauthorized-no-token  (host is ALIVE. A configured token is what
#                          authenticates it, so the probe may not see 2xx; an empty one means the
#                          caller never wired the credential and the retry would 401 too)
#   2xx                    ready only if $model is routed, else skip, reason=model-not-routed
#   any other status       skip, reason=gateway-error    (the gateway answered, but not as a gateway)
#
# Every state writes `fallback=ready|skip` and a greppable `fallback-reason=<state>` to $GITHUB_OUTPUT,
# and always exits 0: an unreachable gateway must skip the fallback, never fail the job.
#
# Required env: FALLBACK_BASE_URL, FALLBACK_MODEL. Optional: FALLBACK_AUTH_TOKEN, GITHUB_OUTPUT.
set -uo pipefail

url="${FALLBACK_BASE_URL%/}"
model="${FALLBACK_MODEL:-}"
auth=()
if [ -n "${FALLBACK_AUTH_TOKEN:-}" ]; then auth=(-H "Authorization: Bearer $FALLBACK_AUTH_TOKEN"); fi

emit() {
  printf 'fallback=%s\n' "$1" >> "${GITHUB_OUTPUT:-/dev/null}"
  printf 'fallback-reason=%s\n' "$2" >> "${GITHUB_OUTPUT:-/dev/null}"
  printf 'fallback: %s at %s\n' "$2" "${url:-<unset>}"
}

if [ -z "$url" ]; then
  emit skip no-url
  exit 0
fi

echo "--- checking $url/v1/models for ${model:-<unset>} ---"
# -sS not -sf: the status code is the answer, and `-f` would throw it away on any 4xx.
probe="$(curl -sS --connect-timeout 10 --max-time 30 "${auth[@]}" -o - -w '%{http_code}' "$url/v1/models" 2>/dev/null)"
status="${probe##*$'\n'}"
body="${probe%$'\n'*}"
[ "$status" = "$body" ] && body=""

case "$status" in
  000)
    emit skip unreachable
    exit 0
    ;;
  401 | 403)
    # Alive and asking for credentials. The fallback step sends FALLBACK_AUTH_TOKEN, so this is the
    # expected state when the gateway requires a bearer token; skipping here would turn a credential
    # problem into a silent skip that looks like "gateway down". But an EMPTY token is the one case
    # where the retry cannot succeed either: the caller never wired the credential, so the endpoint is
    # configured without a key. Skip with its own reason instead of spending a doomed request.
    if [ -z "${FALLBACK_AUTH_TOKEN:-}" ]; then
      emit skip unauthorized-no-token
      exit 0
    fi
    emit ready unauthorized
    exit 0
    ;;
  2??) ;;
  *)
    emit skip "gateway-error(http $status)"
    exit 0
    ;;
esac

if [ -z "$model" ]; then
  emit skip no-model
  exit 0
fi
if ! printf '%s' "$body" | grep -Eq "\"id\"[[:space:]]*:[[:space:]]*\"$model\""; then
  emit skip model-not-routed
  exit 0
fi
emit ready routed