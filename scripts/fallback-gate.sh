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
#   401 / 403              skip either way, because the probe already carried the credential the
#                          retry would carry and the gateway just refused it:
#                            reason=unauthorized-no-token  (no token wired; the retry would 401 too)
#                            reason=unauthorized-bad-token (a token WAS sent and was rejected, so it
#                               is the wrong shape or revoked; the retry cannot succeed either)
#                          Neither reads as "gateway down": the host answered.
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
probe="$(curl -sS --connect-timeout 10 --max-time 30 "${auth[@]}" -o - -w '\n%{http_code}' "$url/v1/models" 2>/dev/null)"
status="${probe##*$'\n'}"
body="${probe%$'\n'*}"
[ "$status" = "$body" ] && body=""

case "$status" in
  000)
    emit skip unreachable
    exit 0
    ;;
  401 | 403)
    # The host answered, so it is alive — but "alive" is not "usable", and which of the two this is
    # depends on whether the probe carried a credential.
    #
    #   no token wired     skip, unauthorized-no-token. The caller configured the endpoint without a
    #                      key; the retry would 401 too. A caller mistake, not a gateway verdict.
    #   token sent, 401    skip, unauthorized-bad-token. The probe carried the SAME credential the
    #                      retry will carry, so the gateway has already rejected it: wrong shape,
    #                      wrong audience, or revoked. Retrying spends a request to learn nothing.
    #
    # Both skip. Neither is `gateway-error` or `unreachable`: the gateway is up and speaking, and the
    # reason must name the credential, not the network.
    if [ -z "${FALLBACK_AUTH_TOKEN:-}" ]; then
      emit skip unauthorized-no-token
    else
      emit skip unauthorized-bad-token
    fi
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