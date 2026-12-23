"""Structure tests for the two setup skills: they exist, are linked from the entry points, and the
variable and secret names they give are the ones the workflows and callers use."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SET_UP = ROOT / "skills" / "set-up-ci-flows" / "SKILL.md"
CONNECT = ROOT / "skills" / "connect-secrets-manager" / "SKILL.md"
INFISICAL = ROOT / "skills" / "connect-secrets-manager" / "references" / "infisical.md"
REVIEW_WORKFLOW = ROOT / ".github" / "workflows" / "claude-code-review.yml"
MENTION_CALLER = ROOT / "examples" / "claude-mention-caller.yml"
REVIEW_CALLER = ROOT / "examples" / "caller.yml"


def text(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def frontmatter(p: Path) -> dict:
    m = re.match(r"---\n(.*?)\n---\n", text(p), re.S)
    assert m, f"{p} has no frontmatter"
    return yaml.safe_load(m.group(1))


def links(p: Path) -> set[Path]:
    """Resolved targets of the relative markdown links in a file (anchors dropped)."""
    out = set()
    for target in re.findall(r"\]\((?!https?:|#)([^)\s]+)\)", text(p)):
        out.add((p.parent / target.split("#")[0]).resolve())
    return out


def test_both_skills_exist_with_a_name_and_a_trigger_description():
    for path, name in ((SET_UP, "set-up-ci-flows"), (CONNECT, "connect-secrets-manager")):
        fm = frontmatter(path)
        assert fm["name"] == name == path.parent.name
        assert len(fm["description"]) > 80 and "Use when" in fm["description"]
    assert INFISICAL.is_file()


def test_every_relative_link_in_the_skills_resolves():
    for path in (SET_UP, CONNECT, INFISICAL):
        for target in links(path):
            assert target.exists(), f"{path.name} links to a missing {target}"


def test_the_skills_link_to_each_other_and_to_the_provider_reference():
    assert CONNECT.resolve() in links(SET_UP)
    assert SET_UP.resolve() in links(CONNECT)
    assert INFISICAL.resolve() in links(CONNECT)
    assert (ROOT / "scripts" / "check-ci-setup.sh").is_file() and "check-ci-setup.sh" in text(SET_UP)


def test_the_entry_points_point_at_set_up_ci_flows():
    assert SET_UP.resolve() in links(ROOT / "README.md")
    assert CONNECT.resolve() in links(ROOT / "README.md")
    assert "skills/set-up-ci-flows/" in text(ROOT / "AGENTS.md")
    assert SET_UP.resolve() in links(ROOT / "skills" / "configure-repo-ci" / "SKILL.md")
    assert SET_UP.resolve() in links(ROOT / "docs" / "onboarding.md")


def test_the_secret_names_in_the_skills_are_the_ones_the_review_workflow_takes():
    workflow = yaml.safe_load(text(REVIEW_WORKFLOW))
    declared = set(workflow.get("on", workflow.get(True))["workflow_call"]["secrets"])
    for name in ("INFISICAL_CLIENT_ID", "INFISICAL_CLIENT_SECRET"):
        assert name in declared
        assert name in text(INFISICAL) and name in text(CONNECT) and name in text(SET_UP)
        assert f"{name}: ${{{{ secrets.{name} }}}}" in text(REVIEW_CALLER)
    # the Claude token and the Apps' credentials are listed in onboarding, not copied into the skills
    fetched = {
        s["with"]["secret-name"]
        for job in workflow["jobs"].values()
        for s in job.get("steps", [])
        if "secret-name" in s.get("with", {})
    }
    assert "CLAUDE_CODE_OAUTH_TOKEN" in fetched
    assert not (fetched - {"CLAUDE_CODE_OAUTH_TOKEN"}) & set(re.findall(r"CI_[A-Z_]+(?:APP_ID|PRIVATE_KEY)", text(INFISICAL)))


def test_the_variable_names_in_the_skills_are_the_ones_the_callers_read():
    review, mention = text(REVIEW_CALLER), text(MENTION_CALLER)
    for name in ("INFISICAL_DOMAIN", "INFISICAL_PROJECT_SLUG"):
        assert f"vars.{name}" in review and f"vars.{name}" in mention
        assert name in text(INFISICAL) and name in text(CONNECT) and name in text(SET_UP)
    assert "vars.CI_CODE_REVIEWER_ENABLED != 'false'" in review
    assert "CI_CODE_REVIEWER_ENABLED" in text(SET_UP)
    # the enable switches of the other agents, as their callers name them
    for caller, var in (
        ("dispatch-caller.yml", "ISSUE_DISPATCH_ENABLED"),
        ("ready-when-green-caller.yml", "READY_WHEN_GREEN_ENABLED"),
    ):
        assert f"vars.{var}" in text(ROOT / "examples" / caller)
        assert var in text(SET_UP)


def test_the_old_variable_name_is_only_mentioned_as_a_leftover():
    for path in (SET_UP, CONNECT, INFISICAL):
        for line in text(path).splitlines():
            if "CLAUDE_REVIEW_ENABLED" in line:
                assert re.search(r"old|leftover|delete", line, re.I), line


def test_the_responder_switch_is_a_real_input_and_is_marked_a_separate_choice():
    doc = yaml.safe_load(text(REVIEW_WORKFLOW))
    inputs = doc.get("on", doc.get(True))["workflow_call"]["inputs"]
    assert "push-runs-on" in inputs and "responder-bot-login" in inputs
    body = text(SET_UP)
    assert "push-runs-on" in body and "separate, explicit choice" in body


def test_the_skills_tell_agents_never_to_handle_secret_values():
    for path in (SET_UP, CONNECT):
        assert re.search(r"[Nn]ever[^.]*secret value", text(path)), path
    for path in (SET_UP, CONNECT, INFISICAL):
        assert not re.search(r"(?i)\b(client_secret|token|password)\s*[:=]\s*\S{12,}", text(path)), path


def test_the_skills_name_the_reviewer_and_say_claude_is_its_model():
    body = text(SET_UP)
    assert "`ci-code-reviewer` is the reviewer" in body and "Claude is the model" in body


def test_set_up_turns_renovate_on_with_the_shared_preset():
    row = next(line for line in text(SET_UP).splitlines() if "**Turn Renovate on**" in line)
    assert "docs/renovate.md#use-it" in row
    assert "## Use it" in text(ROOT / "docs" / "renovate.md")
