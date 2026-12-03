#!/usr/bin/env python3
"""Readiness checks to run before a private repository becomes public.

  check_public_readiness.py --tree DIR          files, workflow safety, token shapes in the tree
  check_public_readiness.py --settings OWNER/NAME   branch protection, fork PR approval, visibility
  check_public_readiness.py --issues OWNER/NAME     issue, PR and comment text against the denylist

Each check prints `PASS|WARN|FAIL <check-id> [detail]` and the exit code is 1 when any check FAILs,
2 for a configuration problem. The output never contains a matched term, line or token: the log of a
repository about to go public must not become the leak. It names the check, a file path or a
denylist entry number, nothing else.

History (secrets, private terms, commit identity) is covered by scripts/scan-secrets.sh,
scripts/check-private-terms.sh --all-history and scripts/check-commit-identity.sh --all-history; the
go-public workflow runs them next to this script. See skills/go-public/SKILL.md.

Settings and issue checks call `gh api` (override the binary with GH_BIN). The denylist is read the
way check-private-terms.sh reads it: PRIVATE_TERMS, then PRIVATE_TERMS_FILE, then
~/.config/private-terms.txt.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

SCAN_SECRETS = Path(__file__).resolve().parent / "scan-secrets.sh"
REQUIRED_FILES = {
    "README.md": ("README.md", "README", "README.rst"),
    "LICENSE": ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"),
    "SECURITY.md": ("SECURITY.md", ".github/SECURITY.md"),
}
STRONG_APPROVAL = "all_external_contributors"


class Report:
    def __init__(self) -> None:
        self.failed = False

    def line(self, level: str, check: str, detail: str = "") -> None:
        print(f"{level} {check}{' ' + detail if detail else ''}")
        if level == "FAIL":
            self.failed = True


def triggers(doc: dict) -> set[str]:
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {str(t) for t in on}
    return {str(t) for t in (on or {})}


def check_tree(root: Path, report: Report) -> None:
    for label, names in REQUIRED_FILES.items():
        if not any((root / n).is_file() for n in names):
            report.line("FAIL", "missing-file", label)
        else:
            report.line("PASS", "required-file", label)

    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        rel = path.relative_to(root).as_posix()
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            report.line("FAIL", "workflow-unparseable", rel)
            continue
        trig = triggers(doc)
        if "pull_request_target" in trig:
            report.line("FAIL", "pull-request-target", rel)
        if trig & {"pull_request", "pull_request_target"}:
            for name, job in (doc.get("jobs") or {}).items():
                runs_on = json.dumps((job or {}).get("runs-on", ""))
                if "self-hosted" in runs_on or "vars." in runs_on:
                    report.line("FAIL", "self-hosted-on-pull-request", f"{rel} job {name}")

    files = _tracked_files(root)
    if files:
        proc = subprocess.run(
            ["bash", str(SCAN_SECRETS), *map(str, files)], capture_output=True, text=True, check=False
        )
        if proc.returncode == 2:
            report.line("FAIL", "secret-scan-error", "an input could not be read")
        for hit in proc.stdout.splitlines():
            kind, _, file = hit.partition(" ")
            report.line("FAIL", "secret-in-tree", f"{kind} {Path(file).relative_to(root).as_posix()}")
        if proc.returncode == 0:
            report.line("PASS", "secret-in-tree")


def _tracked_files(root: Path) -> list[Path]:
    git = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, check=False
    )
    if git.returncode == 0:
        return [root / p for p in git.stdout.split("\0") if p and (root / p).is_file()]
    return [p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts]


def gh_json(args: list[str]) -> object | None:
    proc = subprocess.run(
        [os.environ.get("GH_BIN", "gh"), "api", *args], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        return None
    decoder, text, pos, values = json.JSONDecoder(), proc.stdout.strip(), 0, []
    while pos < len(text):  # `--paginate` prints one JSON array per page
        value, end = decoder.raw_decode(text, pos)
        values.append(value)
        pos = end
        while pos < len(text) and text[pos].isspace():
            pos += 1
    if len(values) == 1:
        return values[0]
    return [item for v in values for item in (v if isinstance(v, list) else [v])]


def check_settings(repo: str, report: Report) -> None:
    info = gh_json([f"repos/{repo}"])
    if not isinstance(info, dict):
        report.line("FAIL", "repo-unreadable", "needs a token that can read the repository")
        return
    if info.get("visibility") == "public":
        report.line("FAIL", "already-public")
        return
    report.line("PASS", "currently-private")
    branch = info.get("default_branch", "main")

    prot = gh_json([f"repos/{repo}/branches/{branch}/protection/required_status_checks"])
    if prot is None:
        report.line("WARN", "branch-protection", "not readable (plan or permission); set it after the flip")
    else:
        contexts = list(prot.get("contexts", [])) + [c.get("context") for c in prot.get("checks", [])]
        if "ci-ok" in contexts:
            report.line("PASS", "branch-protection")
        else:
            report.line("FAIL", "branch-protection", "ci-ok is not a required check")

    fork = gh_json([f"repos/{repo}/actions/permissions/fork-pr-contributor-approval"])
    if fork is None:
        report.line("WARN", "fork-pr-approval", "not readable; set approval for all outside collaborators")
    elif fork.get("approval_policy") == STRONG_APPROVAL:
        report.line("PASS", "fork-pr-approval")
    else:
        report.line("FAIL", "fork-pr-approval", f"approval_policy must be {STRONG_APPROVAL}")


def load_denylist() -> list[re.Pattern[str]] | None:
    text = os.environ.get("PRIVATE_TERMS")
    if not text:
        for path in (os.environ.get("PRIVATE_TERMS_FILE"), str(Path.home() / ".config" / "private-terms.txt")):
            if path and Path(path).is_file():
                text = Path(path).read_text(encoding="utf-8")
                break
    if not text:
        return None
    patterns = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        try:
            patterns.append(re.compile(raw.strip(), re.IGNORECASE))
        except re.error:
            print("PRIVATE_TERMS has an invalid pattern", file=sys.stderr)
            sys.exit(2)
    return patterns


def check_issues(repo: str, report: Report) -> None:
    patterns = load_denylist()
    if patterns is None:
        print("PRIVATE_TERMS is not set; the issue text check fails closed", file=sys.stderr)
        sys.exit(2)
    fetched = {
        "issue": gh_json(["--paginate", "-f", "state=all", "-f", "per_page=100", f"repos/{repo}/issues"]),
        "comment": gh_json(["--paginate", "-f", "per_page=100", f"repos/{repo}/issues/comments"]),
    }
    clean = True
    for kind, items in fetched.items():
        if items is None:
            report.line("FAIL", "issue-text-unreadable", kind)
            continue
        for item in items:
            text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
            for number, pattern in enumerate(patterns, start=1):
                if pattern.search(text):
                    clean = False
                    ref = item.get("number") or item.get("id")
                    report.line("FAIL", "issue-text", f"{kind} {ref} denylist entry {number}")
    if clean:
        report.line("PASS", "issue-text")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tree", metavar="DIR")
    parser.add_argument("--settings", metavar="OWNER/NAME")
    parser.add_argument("--issues", metavar="OWNER/NAME")
    args = parser.parse_args()
    if not (args.tree or args.settings or args.issues):
        parser.error("give at least one of --tree, --settings, --issues")
    report = Report()
    if args.tree:
        check_tree(Path(args.tree), report)
    if args.settings:
        check_settings(args.settings, report)
    if args.issues:
        check_issues(args.issues, report)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
