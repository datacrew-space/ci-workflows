"""Runs scripts/check-ci-setup.sh against a stub `gh`, as the wizard flow tests do.

The check is read-only and must never turn a failed API call into PASS or MISSING: that is UNKNOWN.
"""

import base64
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check-ci-setup.sh"
CALLER_TEMPLATE = (ROOT / "examples" / "caller.yml").read_text(encoding="utf-8")
SHA = "b" * 40
REVIEWER = "ci-code-reviewer[bot]"
SENTINEL = "https://sentinel-host.example.invalid"

# FAIL is a comma list of the calls that fail with HTTP 500: secrets, variables, orgsecrets, orgvars, repo, list, caller, pulls, reviews.
GH_STUB = r"""#!/usr/bin/env bash
echo "gh $*" >> "$STUB_LOG"
fails() { case ",${STUB_FAIL:-}," in *",$1,"*) echo "HTTP 500: server error" >&2; exit 1 ;; esac; }
not_found() { echo "HTTP 404: Not Found" >&2; exit 1; }
case "$1 $2" in
  "secret list") fails secrets; for n in ${STUB_SECRETS:-}; do echo "$n"; done; exit 0 ;;
  "variable list") fails variables; for kv in ${STUB_VARS:-}; do echo "${kv%%=*}"; done; exit 0 ;;
esac
if [ "$1" = api ]; then
  case "$2" in
    repos/o/r/actions/organization-secrets) fails orgsecrets; for n in ${STUB_ORG_SECRETS:-}; do echo "$n"; done; exit 0 ;;
    repos/o/r/actions/variables/*)
      for kv in ${STUB_VARS:-}; do if [ "${kv%%=*}" = "${2##*/}" ]; then echo "${kv#*=}"; exit 0; fi; done
      not_found ;;
    repos/o/r/actions/organization-variables)
      fails orgvars
      case "$*" in
        *select*) for kv in ${STUB_ORG_VARS:-}; do if [ "${kv%%=*}" = CI_CODE_REVIEWER_ENABLED ]; then echo "${kv#*=}"; fi; done ;;
        *) for kv in ${STUB_ORG_VARS:-}; do echo "${kv%%=*}"; done ;;
      esac
      exit 0 ;;
    repos/o/r) fails repo; echo main; exit 0 ;;
    repos/o/r/contents/.github/workflows\?*)
      fails list
      if [ -n "${STUB_WF_LIST+x}" ]; then for n in $STUB_WF_LIST; do echo "$n"; done
      elif [ -f "$STUB_CALLER" ]; then echo claude-code-review.yml; fi
      exit 0 ;;
    repos/o/r/contents/.github/workflows/*)
      fails caller
      p="${2#repos/o/r/contents/.github/workflows/}"; p="${p%%\?*}"
      if [ -n "${STUB_WFDIR:-}" ] && [ -f "$STUB_WFDIR/$p" ]; then base64 < "$STUB_WFDIR/$p"; exit 0; fi
      if [ "$p" = claude-code-review.yml ] && [ -f "$STUB_CALLER" ]; then base64 < "$STUB_CALLER"; exit 0; fi
      not_found ;;
    repos/o/r/contents/*)
      p="${2#repos/o/r/contents/}"; p="${p%%\?*}"
      case " ${STUB_PROMPTS:-} " in *" $p "*) echo "$p"; exit 0 ;; esac
      not_found ;;
    repos/o/r/pulls\?*) fails pulls; for n in ${STUB_PRS:-}; do echo "$n"; done; exit 0 ;;
    repos/o/r/pulls/*/reviews*)
      fails reviews
      n="${2#repos/o/r/pulls/}"; n="${n%%/*}"
      if [ "$n" = "${STUB_REVIEW_PR:-}" ]; then
        case "$*" in *"${STUB_REVIEW_LOGIN:-x}"*) echo COMMENTED ;; esac
      fi
      exit 0 ;;
  esac
fi
echo "unexpected gh call: $*" >&2
exit 3
"""

GOOD = {
    "secrets": "INFISICAL_CLIENT_ID INFISICAL_CLIENT_SECRET",
    "variables": f"INFISICAL_DOMAIN={SENTINEL} INFISICAL_PROJECT_SLUG=proj",
    "org_secrets": "",
    "org_vars": "",
    "prompts": ".agents/agents/code-reviewer.md .agents/agents/review-responder.md",
    "prs": "12 11 10",
    "review_pr": "11",
}


def caller_text(uses_ref=SHA, tooling_ref=SHA, extra="") -> str:
    text = CALLER_TEMPLATE.replace("uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@<COMMIT_SHA>",
                                   f"uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@{uses_ref}")
    text = text.replace("tooling-ref: <COMMIT_SHA>", f"tooling-ref: {tooling_ref}")
    assert not [ln for ln in text.splitlines() if "<COMMIT_SHA>" in ln and not ln.lstrip().startswith("#")]
    return text + extra


@pytest.fixture
def check(tmp_path):
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "gh").write_text(GH_STUB, encoding="utf-8", newline="\n")
    (stub / "gh").chmod(0o755)
    log = stub / "calls.log"
    log.write_text("", encoding="utf-8")
    caller = stub / "caller.yml"
    wfdir = stub / "wf"
    wfdir.mkdir()

    def go(*, caller_body: str | None = None, fail: str = "", review_login: str = REVIEWER, args=("o/r",), extra_env=None, **over):
        cfg = {**GOOD, **over}
        if caller_body is not None:
            caller.write_text(caller_body, encoding="utf-8", newline="\n")
        env = {k: v for k, v in os.environ.items() if k not in ("SHELLOPTS", "GH_REPO", "CI_REVIEWER_LOGIN")}
        env.update(
            PATH=f"{stub.as_posix()}{os.pathsep}{env['PATH']}",
            STUB_LOG=log.as_posix(),
            STUB_CALLER=caller.as_posix(),
            STUB_SECRETS=cfg["secrets"],
            STUB_VARS=cfg["variables"],
            STUB_ORG_SECRETS=cfg["org_secrets"],
            STUB_ORG_VARS=cfg["org_vars"],
            STUB_PROMPTS=cfg["prompts"],
            STUB_PRS=cfg["prs"],
            STUB_REVIEW_PR=cfg["review_pr"],
            STUB_REVIEW_LOGIN=review_login,
            STUB_FAIL=fail,
            STUB_WFDIR=wfdir.as_posix(),
        )
        env.update(extra_env or {})
        proc = subprocess.run(["bash", str(CHECK), *args], capture_output=True, env=env, timeout=60, check=False)
        return proc.returncode, proc.stdout.decode(errors="replace"), proc.stderr.decode(errors="replace")

    go.workflows = lambda files: [
        (wfdir / name).write_text(body, encoding="utf-8", newline="\n") for name, body in files.items()
    ] and ",".join(files)
    go.calls = lambda: log.read_text(encoding="utf-8")
    return go


def status_of(out: str, item: str) -> str:
    for line in out.splitlines():
        if item in line:
            return line.split()[0]
    raise AssertionError(f"no line for {item!r} in:\n{out}")


def test_a_fully_set_up_repository_passes(check):
    code, out, err = check(caller_body=caller_text())
    assert code == 0, out + err
    assert "MISSING" not in out and "UNKNOWN" not in out
    assert status_of(out, "latest review by") == "PASS"
    assert status_of(out, "responder (push") == "INFO" and "OFF" in out


def test_it_is_read_only_and_never_prints_a_value(check):
    code, out, err = check(caller_body=caller_text())
    assert code == 0
    assert SENTINEL not in out + err  # a variable value is not shown
    for line in check.calls().splitlines():
        assert line.startswith(("gh secret list", "gh variable list", "gh api ")), line
        assert " set" not in line and "delete" not in line and "-X" not in line and "--method" not in line
    assert "actions/variables/CI_CODE_REVIEWER_ENABLED" not in check.calls()  # unset: nothing to read
    assert "actions/variables/INFISICAL_DOMAIN" not in check.calls()


@pytest.mark.parametrize("name", ["INFISICAL_CLIENT_ID", "INFISICAL_CLIENT_SECRET"])
def test_a_missing_secret_fails_by_name(check, name):
    present = " ".join(n for n in GOOD["secrets"].split() if n != name)
    code, out, _ = check(caller_body=caller_text(), secrets=present)
    assert code == 1
    assert status_of(out, f"secret {name}") == "MISSING"


@pytest.mark.parametrize("name", ["INFISICAL_DOMAIN", "INFISICAL_PROJECT_SLUG"])
def test_a_missing_variable_fails_by_name(check, name):
    present = " ".join(kv for kv in GOOD["variables"].split() if not kv.startswith(name + "="))
    code, out, _ = check(caller_body=caller_text(), variables=present)
    assert code == 1
    assert status_of(out, f"variable {name}") == "MISSING"


def switch_line(out: str) -> str:
    return next(ln for ln in out.splitlines() if "variable CI_CODE_REVIEWER_ENABLED" in ln)


def test_an_unset_switch_is_on_by_default_and_passes(check):
    code, out, _ = check(caller_body=caller_text())
    assert code == 0, out
    assert status_of(out, "variable CI_CODE_REVIEWER_ENABLED") == "PASS"
    assert "on by default" in switch_line(out)


@pytest.mark.parametrize("value", ["true", "TRUE", "yes", "0"])
def test_any_switch_value_but_false_is_on(check, value):
    code, out, _ = check(caller_body=caller_text(), variables=f"{GOOD['variables']} CI_CODE_REVIEWER_ENABLED={value}")
    assert code == 0, out
    assert status_of(out, "variable CI_CODE_REVIEWER_ENABLED") == "PASS"


def test_a_false_switch_is_reported_off_as_a_warning_that_does_not_fail_the_run(check):
    code, out, _ = check(caller_body=caller_text(), variables=f"{GOOD['variables']} CI_CODE_REVIEWER_ENABLED=false")
    assert code == 0, out
    assert status_of(out, "variable CI_CODE_REVIEWER_ENABLED") == "WARN"
    assert "reviewer is off" in switch_line(out)


def test_the_repository_switch_is_read_through_the_api_and_never_with_gh_variable_get(check):
    """gh 2.46.0 has no `gh variable get`: the read must be an API GET, or the item goes UNKNOWN."""
    code, out, _ = check(
        caller_body=caller_text(), variables=f"{GOOD['variables']} CI_CODE_REVIEWER_ENABLED=true"
    )
    assert code == 0, out
    assert "gh api repos/o/r/actions/variables/CI_CODE_REVIEWER_ENABLED" in check.calls()
    assert "gh variable get" not in check.calls()


def test_a_repository_variable_is_reported_from_the_list_and_read_for_its_value_only_when_needed(check):
    """`gh variable list` gives names, not values. Every variable is a PASS on its name alone; the API
    read happens only for CI_CODE_REVIEWER_ENABLED, and never for the rest."""
    code, out, _ = check(caller_body=caller_text())
    assert code == 0, out
    for name in ("INFISICAL_DOMAIN", "INFISICAL_PROJECT_SLUG"):
        assert status_of(out, f"variable {name}") == "PASS"
    assert "gh api repos/o/r/actions/variables/INFISICAL_DOMAIN" not in check.calls()
    assert "gh api repos/o/r/actions/variables/INFISICAL_PROJECT_SLUG" not in check.calls()


def test_a_required_variable_absent_from_both_lists_is_missing_and_fails_the_run(check):
    """`gh variable list` reports names only. A required name in neither list is MISSING, and a
    MISSING required item makes the exit status non-zero — a green run cannot hide it."""
    code, out, _ = check(caller_body=caller_text(), variables="INFISICAL_PROJECT_SLUG=proj")
    assert status_of(out, "variable INFISICAL_DOMAIN") == "MISSING", out
    assert code != 0, out


def test_an_organization_false_switch_is_off_and_a_repository_value_overrides_it(check):
    code, out, _ = check(caller_body=caller_text(), org_vars="CI_CODE_REVIEWER_ENABLED=false")
    assert status_of(out, "variable CI_CODE_REVIEWER_ENABLED") == "WARN" and "organization" in switch_line(out)
    code, out, _ = check(
        caller_body=caller_text(), org_vars="CI_CODE_REVIEWER_ENABLED=false",
        variables=f"{GOOD['variables']} CI_CODE_REVIEWER_ENABLED=true",
    )
    assert code == 0, out
    assert status_of(out, "variable CI_CODE_REVIEWER_ENABLED") == "PASS" and "repository" in switch_line(out)


def test_organization_level_secrets_and_variables_count(check):
    code, out, _ = check(
        caller_body=caller_text(),
        secrets="",
        variables="",
        org_secrets=GOOD["secrets"],
        org_vars=f"INFISICAL_DOMAIN={SENTINEL} INFISICAL_PROJECT_SLUG=proj",
    )
    assert code == 0, out
    assert "organization-level" in out
    assert SENTINEL not in out
    for item in ("secret INFISICAL_CLIENT_ID", "variable INFISICAL_DOMAIN"):
        assert status_of(out, item) == "PASS"


def test_a_missing_item_says_when_org_values_are_not_visible(check):
    code, out, _ = check(caller_body=caller_text(), secrets="INFISICAL_CLIENT_ID", fail="orgsecrets")
    assert code == 1
    assert status_of(out, "secret INFISICAL_CLIENT_SECRET") == "MISSING"
    assert "organization-level values are not visible" in out
    code, out, _ = check(caller_body=caller_text(), secrets="INFISICAL_CLIENT_ID")  # org list visible and empty
    assert "not visible" not in out


def test_a_failed_secret_list_is_unknown_not_missing_or_pass(check):
    code, out, _ = check(caller_body=caller_text(), fail="secrets")
    assert code == 1
    for name in ("INFISICAL_CLIENT_ID", "INFISICAL_CLIENT_SECRET"):
        assert status_of(out, f"secret {name}") == "UNKNOWN"


def test_a_failed_variable_list_is_unknown_not_missing_or_pass(check):
    code, out, _ = check(caller_body=caller_text(), fail="variables")
    assert code == 1
    for name in ("INFISICAL_DOMAIN", "INFISICAL_PROJECT_SLUG", "CI_CODE_REVIEWER_ENABLED"):
        assert status_of(out, f"variable {name}") == "UNKNOWN"
    assert status_of(out, "old variable") == "UNKNOWN"


def test_the_old_variable_is_flagged_as_a_leftover_without_failing(check):
    code, out, _ = check(caller_body=caller_text(), variables=GOOD["variables"] + " CLAUDE_REVIEW_ENABLED=true")
    assert code == 0, out
    assert status_of(out, "old variable CLAUDE_REVIEW_ENABLED") == "WARN"
    assert "leftover" in out


def test_no_caller_on_the_default_branch_is_missing(check, tmp_path):
    code, out, _ = check()  # no caller file written: the stub answers 404
    assert code == 1
    assert status_of(out, "caller .github") == "MISSING"
    assert status_of(out, "uses ref equals tooling-ref") == "MISSING"
    assert status_of(out, "ref pinned") == "MISSING"


def test_a_failed_caller_fetch_is_unknown_and_so_are_its_dependants(check):
    code, out, _ = check(caller_body=caller_text(), fail="caller")
    assert code == 1
    assert status_of(out, "caller .github") == "UNKNOWN"
    assert status_of(out, "uses ref equals tooling-ref") == "UNKNOWN"
    assert status_of(out, "ref pinned") == "UNKNOWN"
    assert status_of(out, "responder (push") == "UNKNOWN"


def test_a_failed_default_branch_lookup_is_unknown(check):
    code, out, _ = check(caller_body=caller_text(), fail="repo")
    assert code == 1
    assert status_of(out, "caller .github") == "UNKNOWN"
    assert status_of(out, "reviewer prompt") == "UNKNOWN"


def test_uses_ref_and_tooling_ref_must_match(check):
    code, out, _ = check(caller_body=caller_text(uses_ref="c" * 40))
    assert code == 1
    assert status_of(out, "uses ref equals tooling-ref") == "MISSING"


@pytest.mark.parametrize("ref", ["main", "v1", "c" * 39, "C" * 40])
def test_a_ref_that_is_not_a_40_hex_sha_is_missing(check, ref):
    code, out, _ = check(caller_body=caller_text(uses_ref=ref, tooling_ref=ref))
    assert code == 1
    assert status_of(out, "uses ref equals tooling-ref") == "PASS"
    assert status_of(out, "ref pinned") == "MISSING"


def test_a_commented_tooling_ref_is_not_read_as_the_setting(check):
    body = caller_text().replace(f"      tooling-ref: {SHA}\n", f"      # tooling-ref: {SHA}\n")
    code, out, _ = check(caller_body=body)
    assert code == 1
    assert status_of(out, "uses ref equals tooling-ref") == "MISSING"


def test_missing_prompts_warn_but_do_not_fail(check):
    code, out, _ = check(caller_body=caller_text(), prompts="")
    assert code == 0, out
    assert status_of(out, "reviewer prompt") == "WARN" and status_of(out, "responder prompt") == "WARN"
    assert "generic template" in out


def test_a_custom_prompt_path_in_the_caller_is_the_one_checked(check):
    body = caller_text().replace(
        "      # reviewer-agent: .agents/agents/code-reviewer.md", "      reviewer-agent: docs/my-reviewer.md"
    )
    code, out, _ = check(caller_body=body, prompts="docs/my-reviewer.md")
    assert code == 0, out
    assert "reviewer prompt docs/my-reviewer.md" in out and status_of(out, "reviewer prompt") == "PASS"


def test_the_responder_is_reported_on_only_when_push_runs_on_is_set(check):
    body = caller_text().replace("      # push-runs-on: '\"ubuntu-latest\"'", "      push-runs-on: '\"ubuntu-latest\"'")
    assert "\n      push-runs-on:" in body
    code, out, _ = check(caller_body=body)
    assert code == 0, out
    assert status_of(out, "responder (push") == "INFO" and "ON" in out and "OFF" not in out


def test_no_review_by_the_reviewer_is_missing(check):
    code, out, _ = check(caller_body=caller_text(), review_pr="")
    assert code == 1
    assert status_of(out, "latest review by") == "MISSING"


def test_a_review_by_another_login_does_not_count(check):
    code, out, _ = check(caller_body=caller_text(), review_login="someone-else")
    assert code == 1
    assert status_of(out, "latest review by") == "MISSING"


def test_a_custom_reviewer_login_can_be_given_through_the_environment(check):
    code, out, _ = check(
        caller_body=caller_text(), review_login="acme-reviewer[bot]", extra_env={"CI_REVIEWER_LOGIN": "acme-reviewer[bot]"}
    )
    assert code == 0, out
    assert status_of(out, "latest review by acme-reviewer[bot]") == "PASS"


def test_a_failed_review_lookup_is_unknown_not_missing(check):
    code, out, _ = check(caller_body=caller_text(), fail="reviews")
    assert code == 1
    assert status_of(out, "latest review by") == "UNKNOWN"


def test_a_failed_pull_request_list_is_unknown_not_missing(check):
    code, out, _ = check(caller_body=caller_text(), fail="pulls")
    assert code == 1
    assert status_of(out, "latest review by") == "UNKNOWN"


def test_a_repository_with_no_pull_requests_has_no_proof(check):
    code, out, _ = check(caller_body=caller_text(), prs="", review_pr="")
    assert code == 1
    assert status_of(out, "latest review by") == "MISSING"


@pytest.mark.parametrize("arg", ["", "not-a-repo", "a/b/c", "o/r; rm -rf x"])
def test_a_bad_repository_argument_is_refused_before_any_call(check, arg):
    args = (arg,) if arg else ()
    code, out, err = check(args=args)
    assert code == 2
    assert "usage" in err
    assert check.calls() == ""


REUSABLE_ONLY = "name: reusable\non:\n  workflow_call:\njobs:\n  review:\n    runs-on: ubuntu-latest\n"
LOCAL_CALLER = "on: pull_request\njobs:\n  r:\n    uses: ./.github/workflows/claude-code-review.yml\n"


def test_a_caller_with_another_file_name_is_found(check):
    names = check.workflows({"review.yml": caller_text(), "claude-code-review.yml": REUSABLE_ONLY, "ci.yml": "on: push\n"})
    code, out, err = check(extra_env={"STUB_WF_LIST": "ci.yml claude-code-review.yml review.yml"})
    assert code == 0, out + err
    assert status_of(out, "caller .github") == "PASS" and "review.yml" in out
    assert status_of(out, "uses ref equals tooling-ref") == "PASS"
    assert status_of(out, "ref pinned") == "PASS"
    assert names


def test_the_reusable_workflow_itself_is_not_taken_for_the_caller(check):
    check.workflows({"claude-code-review.yml": REUSABLE_ONLY, "ci.yml": "on: push\n"})
    code, out, _ = check(extra_env={"STUB_WF_LIST": "claude-code-review.yml ci.yml"})
    assert code == 1
    assert status_of(out, "caller .github") == "MISSING"
    assert status_of(out, "uses ref equals tooling-ref") == "MISSING"


def test_workflows_that_do_not_call_it_are_missing(check):
    check.workflows({"ci.yml": "on: push\n"})
    code, out, _ = check(extra_env={"STUB_WF_LIST": "ci.yml"})
    assert code == 1 and status_of(out, "caller .github") == "MISSING"


def test_a_failed_workflow_listing_is_unknown(check):
    code, out, _ = check(caller_body=caller_text(), fail="list")
    assert code == 1
    assert status_of(out, "caller .github") == "UNKNOWN"
    assert status_of(out, "uses ref equals tooling-ref") == "UNKNOWN"


def test_a_call_only_in_a_comment_is_not_a_caller(check):
    commented = "# uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@" + SHA + "\non: push\n"
    check.workflows({"review.yml": commented})
    code, out, _ = check(extra_env={"STUB_WF_LIST": "review.yml"})
    assert code == 1 and status_of(out, "caller .github") == "MISSING"


def test_a_local_call_has_no_ref_to_pin_and_is_not_missing(check):
    check.workflows({"review.yml": LOCAL_CALLER})
    code, out, err = check(extra_env={"STUB_WF_LIST": "review.yml"})
    assert code == 0, out + err
    assert status_of(out, "caller .github") == "PASS"
    assert status_of(out, "uses ref equals tooling-ref") == "INFO"
    assert status_of(out, "ref pinned") == "INFO"


def test_the_script_runs_with_errexit_nounset_and_pipefail():
    assert "\nset -euo pipefail\n" in CHECK.read_text(encoding="utf-8")


RESULT_LINE = "Result: a required item is MISSING or UNKNOWN."


@pytest.mark.parametrize("fail", ["secrets", "variables", "repo", "list", "pulls", "reviews"])
def test_a_failed_call_still_reports_every_item_and_the_result_line(check, fail):
    code, out, _ = check(caller_body=caller_text(), fail=fail)
    assert code == 1
    assert out.rstrip().splitlines()[-1] == RESULT_LINE
    assert "responder (push-runs-on)" in out and "prompt" in out


def test_a_caller_without_ref_or_tooling_ref_still_reports_everything(check):
    body = "on: pull_request\njobs:\n  r:\n    uses: datacrew-space/ci-workflows/.github/workflows/claude-code-review.yml@" + SHA + "\n"
    code, out, _ = check(caller_body=body)
    assert code == 1
    assert status_of(out, "uses ref equals tooling-ref") == "MISSING"
    assert out.rstrip().splitlines()[-1] == RESULT_LINE and "latest review by" in out


def test_no_reviews_found_still_prints_the_result_line(check):
    code, out, _ = check(caller_body=caller_text(), review_login="someone-else[bot]")
    assert code == 1
    assert status_of(out, "latest review by") == "MISSING"
    assert out.rstrip().splitlines()[-1] == RESULT_LINE
