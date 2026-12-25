"""The shared Renovate preset bumps every ci-workflows pin of a repository together.

`configs/renovate-ci-workflows.json` is extended by other repositories. It must see the places a
repository pins this one (reusable-workflow `uses: ...@<sha>`, the `tooling-ref:` input and the
pre-commit `rev:`), and nothing else. Renovate itself is the final check (see docs/renovate.md); these
tests run the preset's own patterns over a sample so a broken regex fails here.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRESET_PATH = ROOT / "configs" / "renovate-ci-workflows.json"

SHA = "6d2642bcce4a33b3364f8f539cf94b674726b4c2"
OTHER_SHA = "c382df46dff8241ebe8f06dabc58b9956ce11d57"

SAMPLE_WORKFLOW = f"""\
jobs:
  python:
    uses: datacrew-space/ci-workflows/.github/workflows/python-ci.yml@{SHA}
    with:
      tooling-ref: {SHA}
"""

SAMPLE_PRE_COMMIT = f"""\
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.6
    hooks:
      - id: ruff-check
  - repo: https://github.com/datacrew-space/ci-workflows
    rev: {SHA} # keep equal to tooling-ref
    hooks:
      - id: private-terms
"""


def preset() -> dict:
    return json.loads(PRESET_PATH.read_text())


def manager() -> dict:
    managers = preset()["customManagers"]
    assert len(managers) == 1
    return managers[0]


def js_regex(pattern: str) -> re.Pattern:
    """Renovate patterns are JavaScript regexes; the only syntax difference used is `(?<name>`."""
    return re.compile(pattern.replace("(?<", "(?P<"))


def digests(text: str) -> list[str]:
    """Every commit the preset would extract from `text`, in match order per pattern."""
    found = []
    for pattern in manager()["matchStrings"]:
        found += [m.group("currentDigest") for m in js_regex(pattern).finditer(text)]
    return found


def file_selected(path: str) -> bool:
    patterns = [js_regex(p.strip("/")) for p in manager()["managerFilePatterns"]]
    return any(p.search(path) for p in patterns)


def test_preset_extracts_all_three_pins():
    assert digests(SAMPLE_WORKFLOW) == [SHA, SHA]
    assert digests(SAMPLE_PRE_COMMIT) == [SHA]


def test_each_pin_is_matched_by_its_own_pattern():
    uses, tooling_ref, rev = manager()["matchStrings"]
    assert [m.group("currentDigest") for m in js_regex(uses).finditer(SAMPLE_WORKFLOW)] == [SHA]
    assert [m.group("currentDigest") for m in js_regex(tooling_ref).finditer(SAMPLE_WORKFLOW)] == [SHA]
    assert [m.group("currentDigest") for m in js_regex(rev).finditer(SAMPLE_PRE_COMMIT)] == [SHA]


def test_an_action_pin_is_matched_and_another_repositorys_action_is_not():
    ours = f"      - uses: datacrew-space/ci-workflows/actions/publish-pypi@{SHA}\n"
    assert digests(ours) == [SHA]
    assert digests(ours.replace("ci-workflows", "other-repo")) == []
    assert digests(ours.replace(SHA, "main")) == []


def test_quoted_tooling_ref_and_comment_between_repo_and_rev_are_matched():
    text = (
        f'      tooling-ref: "{OTHER_SHA}"\n'
        "  - repo: https://github.com/datacrew-space/ci-workflows\n"
        "    # pinned with tooling-ref\n"
        f"    rev: {OTHER_SHA}\n"
    )
    assert digests(text) == [OTHER_SHA, OTHER_SHA]


def test_other_pins_are_not_matched():
    not_ours = f"""\
jobs:
  other-org:
    uses: some-org/ci-workflows/.github/workflows/python-ci.yml@{SHA}
  other-repo:
    uses: datacrew-space/other-repo/.github/workflows/python-ci.yml@{SHA}
  tag:
    uses: datacrew-space/ci-workflows/.github/workflows/python-ci.yml@v1
  branch:
    uses: datacrew-space/ci-workflows/.github/workflows/guards.yml@main
    with:
      tooling-ref: main
  short:
    uses: datacrew-space/ci-workflows/.github/workflows/python-ci.yml@{SHA[:39]}
    with:
      tooling-ref: {SHA[:39]}
  action:
    uses: actions/checkout@{SHA}
"""
    assert digests(not_ours) == []


def test_rev_of_another_hook_repo_is_not_matched():
    # The ci-workflows block has a tag `rev`; the 40-hex `rev` belongs to a different repository.
    text = f"""\
repos:
  - repo: https://github.com/datacrew-space/ci-workflows
    rev: v1.0.0
    hooks:
      - id: private-terms
  - repo: https://github.com/some-org/some-hooks
    rev: {SHA}
    hooks:
      - id: x
"""
    assert digests(text) == []


def test_files_selected():
    for path in [".github/workflows/ci.yml", ".github/workflows/guards.yaml", ".pre-commit-config.yaml", "app/.pre-commit-config.yaml"]:
        assert file_selected(path), path
    for path in ["README.md", "docs/.github/notes.yml", "workflows/ci.yml", "pyproject.toml"]:
        assert not file_selected(path), path


def test_one_grouped_update_owned_by_the_custom_manager():
    config = preset()
    custom = manager()
    assert custom["customType"] == "regex"
    assert custom["datasourceTemplate"] == "git-refs"
    assert custom["depNameTemplate"] == "datacrew-space/ci-workflows"
    assert custom["currentValueTemplate"] == "main"
    for pattern in custom["matchStrings"]:
        assert "(?<currentDigest>[0-9a-f]{40})" in pattern

    rules = config["packageRules"]
    disabled = [r for r in rules if r.get("enabled") is False]
    assert len(disabled) == 1
    assert set(disabled[0]["matchManagers"]) == {"github-actions", "pre-commit"}
    grouped = [r for r in rules if r.get("groupName")]
    assert len(grouped) == 1
    assert grouped[0]["matchManagers"] == ["custom.regex"]
    # Same package names on both rules, so the group catches exactly what the custom manager extracts.
    assert set(grouped[0]["matchPackageNames"]) == set(disabled[0]["matchPackageNames"])
    assert custom["depNameTemplate"] in grouped[0]["matchPackageNames"]
    assert custom["packageNameTemplate"] in grouped[0]["matchPackageNames"]


def test_preset_does_not_replace_the_repository_config():
    # A preset adds rules; it must not switch on automerge or change schedules of the repositories that extend it.
    config = preset()
    assert "extends" not in config
    for rule in config["packageRules"]:
        assert rule.get("automerge", False) is False
        assert "schedule" not in rule


# ---- Python image limit ---------------------------------------------------------------------------
#
# Renovate's config:recommended has no ceiling, so it proposed python 3.14 and 3.15 image bumps in
# consumer repositories. The shared preset limits the official python image to the 3.13 line. These
# tests run the rule's own allowedVersions regex over the tags in use, and check which rule it is.

PYTHON_IMAGE_NAMES = {"python", "docker.io/library/python"}


def python_rule() -> dict:
    matches = [
        rule
        for rule in preset()["packageRules"]
        if PYTHON_IMAGE_NAMES & set(rule.get("matchPackageNames", []))
    ]
    assert len(matches) == 1, "exactly one rule limits the python image"
    return matches[0]


def python_allowed(tag: str) -> bool:
    """Apply the rule's allowedVersions regex to a tag, as Renovate does: /.../ is a regex, full match."""
    pattern = python_rule()["allowedVersions"]
    assert pattern.startswith("/") and pattern.endswith("/"), pattern
    return re.fullmatch(pattern[1:-1], tag) is not None


def test_the_python_rule_is_for_docker_images_only():
    rule = python_rule()
    assert rule["matchDatasources"] == ["docker"]
    assert set(rule["matchPackageNames"]) == PYTHON_IMAGE_NAMES


def test_python_313_patch_and_flavour_tags_are_allowed():
    # The tag forms used in the consumer repositories, and a patch bump on each.
    for tag in (
        "3.13",
        "3.13-slim-trixie",
        "3.13.5-slim-bookworm",
        "3.13.18-slim-bookworm",
        "3.13.18",
        "3.13.19-alpine",
    ):
        assert python_allowed(tag), tag


def test_python_314_and_315_are_blocked_in_every_tag_form():
    for tag in (
        "3.14",
        "3.14-slim-trixie",
        "3.14.0-slim-bookworm",
        "3.15",
        "3.15-slim-trixie",
        "3.15.0-slim-bookworm",
        "3.15.1",
    ):
        assert not python_allowed(tag), tag


def test_python_312_and_older_majors_are_blocked():
    # A limit with a lower bound would be a second rule. Only the ceiling is asked for here.
    assert not python_allowed("3.130")
    assert not python_allowed("4.0")
    assert not python_allowed("3.1-slim")


def test_the_limit_does_not_match_a_prefix_or_suffix_of_another_version():
    assert not python_allowed("3.135")
    assert not python_allowed("13.13")
    assert not python_allowed("x3.13")


def test_the_python_rule_does_not_touch_other_images():
    # Other images are governed by the rest of the preset (unchanged) and by their own rules.
    rule = python_rule()
    assert "node" not in rule["matchPackageNames"]
    assert "matchManagers" not in rule  # the rule is about the image, not the manager
    assert "allowedVersions" in rule and "automerge" not in rule
