#!/usr/bin/env python3
"""Readiness checks to run before a private repository becomes public.

  check_public_readiness.py --tree DIR              files, workflow safety, token shapes in the tree
      [--runner-gate enforced]                      the self-hosted runners refuse untrusted accounts
                                                    (scripts/check_runner_gate.py), so a job routed by
                                                    the pinned select-runner.yml may serve outsiders
  check_public_readiness.py --settings OWNER/NAME   branch protection, fork PR approval, visibility
  check_public_readiness.py --environment OWNER/NAME  the `go-public` environment has required reviewers
  check_public_readiness.py --issues OWNER/NAME     issue, PR and comment text against the denylist
  check_public_readiness.py --fingerprint OWNER/NAME  print a hash of every commit (run inside the
                                                    clone) and of the newest issue and comment edit

Each check prints `PASS|WARN|FAIL <check-id> [detail]` and the exit code is 1 when any check FAILs,
2 for a configuration problem. The output never contains a matched term, line or token: the log of a
repository about to go public must not become the leak. It names the check, a file path (or
`<path hidden>` when the path itself matches the denylist), a denylist entry number, nothing else.

History (secrets, private terms, commit identity) is covered by scripts/scan-history-secrets.sh,
scripts/check-private-terms.sh --all-history and scripts/check-commit-identity.sh --all-history; the
go-public workflow runs them next to this script. See skills/go-public/SKILL.md.

Settings, environment, issue and fingerprint checks call `gh api --method GET` (override the binary
with GH_BIN). Every read says `--method GET`: `gh api -f ...` without it is a POST. Denylist matching
is done by scripts/check-private-terms.sh --stdin, so there is one matcher; it reads PRIVATE_TERMS,
then PRIVATE_TERMS_FILE, then ~/.config/private-terms.txt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

SCAN_SECRETS = Path(__file__).resolve().parent / "scan-secrets.sh"
CHECK_TERMS = Path(__file__).resolve().parent / "check-private-terms.sh"
ENVIRONMENT = "go-public"
# Events an outside user can cause: a fork pull request, an issue, a comment, a star, a wiki edit, a discussion,
# a status or a check suite posted by an outside integration.
# workflow_run fires after one of those workflows, so it is as reachable as they are.
OUTSIDER_TRIGGERS = {
    "pull_request",
    "pull_request_target",
    "pull_request_review",
    "pull_request_review_comment",
    "workflow_run",
    "issue_comment",
    "issues",
    "fork",
    "watch",
    "discussion",
    "discussion_comment",
    "gollum",
    "check_suite",
    "status",
}
# Allowlist: a literal GitHub-hosted label. A custom label, an expression, a matrix value, a runner
# group and a `uses:` job are all refused, because none of them proves where the job runs.
GITHUB_HOSTED = re.compile(r"(ubuntu|windows|macos)-[a-z0-9.]+(-[a-z0-9.]+)*")
REQUIRED_FILES = {
    "README.md": ("README.md", "README", "README.rst"),
    "LICENSE": ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"),
    "SECURITY.md": ("SECURITY.md", ".github/SECURITY.md"),
}
STRONG_APPROVAL = "all_external_contributors"
GATE_ENFORCED = "enforced"
SHARED_USES = re.compile(r"datacrew-space/ci-workflows/\.github/workflows/([\w.-]+)@[0-9a-f]{40}", re.IGNORECASE)
SELECTOR_FILE = "select-runner.yml"


class Report:
    def __init__(self) -> None:
        self.failed = False

    def line(self, level: str, check: str, detail: str = "") -> None:
        print(f"{level} {check}{' ' + detail if detail else ''}")
        if level == "FAIL":
            self.failed = True


@dataclass(frozen=True)
class TermsResult:
    """`clean`, `hits` (hit lines name a label, line and entry number only), or `error`.

    `error` is the matcher failing without a verdict: exit 2 (no usable denylist, `config` is true) or
    exit 1 with no hit line (an invalid pattern, a crashed awk). It is never read as clean.
    """

    status: str
    hits: tuple[str, ...] = ()
    stderr: str = ""
    config: bool = False


def terms_check(text: str, label: str, *, require: bool) -> TermsResult:
    """Run text through check-private-terms.sh --stdin: 0 clean, 1 a match, 2 no usable denylist."""
    cmd = ["bash", str(CHECK_TERMS), *(["--require"] if require else []), "--stdin", label]
    proc = subprocess.run(
        cmd, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    if proc.returncode == 0:
        return TermsResult("clean")
    if proc.returncode == 2:
        return TermsResult("error", stderr=proc.stderr, config=True)
    hits = tuple(line for line in proc.stdout.splitlines() if line.strip())
    if proc.returncode == 1 and hits:
        return TermsResult("hits", hits)
    return TermsResult("error", stderr=proc.stderr)


def shown(text: str) -> str:
    """The text, or `<path hidden>` when it matches the denylist or the matcher fails.

    A missing denylist (config error) shows the text as is; any other failure hides it, because a
    matcher that cannot decide must not be read as "does not match".
    """
    result = terms_check(text, "path", require=False)
    if result.status == "hits" or (result.status == "error" and not result.config):
        return "<path hidden>"
    return text


def hosted_only(runs_on: object) -> bool:
    labels = [runs_on] if isinstance(runs_on, str) else runs_on
    if not isinstance(labels, list) or not labels:
        return False
    return all(isinstance(label, str) and GITHUB_HOSTED.fullmatch(label) for label in labels)


def shared_workflow(job: dict) -> str | None:
    """The file name of the shared workflow a job calls at a full commit SHA, else None."""
    match = SHARED_USES.fullmatch(str(job.get("uses", "")))
    return match.group(1).lower() if match else None


def routed_by_selector(name: str, job: dict, selectors: set[str]) -> bool:
    """True when the job is the pinned selector, or takes its runner from one it needs.

    Only these exact forms count. A literal self-hosted label, a variable, a matrix value or a runner group
    still fails, gate or no gate: such a job would send an outsider's run to a runner that has to refuse it.
    """
    if name in selectors:
        return True
    needs = job.get("needs") or []
    needed = {needs} if isinstance(needs, str) else set(needs)
    shared = shared_workflow(job)
    if "uses" in job and shared is None:
        return False
    value = (job.get("with") or {}).get("runs-on") if "uses" in job else job.get("runs-on")
    value = " ".join(str(value).split())
    for selector in selectors & needed:
        output = f"needs.{selector}.outputs.runs-on"
        if shared is not None:
            allowed = {f"${{{{ {output} }}}}"}
        else:
            allowed = {f"${{{{ fromJSON({output}) }}}}", f"${{{{ fromJSON({output} || '\"ubuntu-latest\"') }}}}"}
        if value in allowed:
            return True
    return False


def triggers(doc: dict) -> set[str]:
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {str(t) for t in on}
    return {str(t) for t in (on or {})}


def check_tree(root: Path, report: Report, runner_gate: str = "") -> None:
    gated = runner_gate.casefold() == GATE_ENFORCED
    if gated:
        report.line("WARN", "runner-gate-declared", "relies on the runners refusing untrusted accounts")
    for label, names in REQUIRED_FILES.items():
        if not any((root / n).is_file() for n in names):
            report.line("FAIL", "missing-file", label)
        else:
            report.line("PASS", "required-file", label)

    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        rel = shown(path.relative_to(root).as_posix())
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            report.line("FAIL", "workflow-unparseable", rel)
            continue
        trig = triggers(doc)
        if "pull_request_target" in trig:
            report.line("FAIL", "pull-request-target", rel)
        if trig & OUTSIDER_TRIGGERS:
            jobs = {name: job or {} for name, job in (doc.get("jobs") or {}).items()}
            selectors = {name for name, job in jobs.items() if shared_workflow(job) == SELECTOR_FILE}
            for name, job in jobs.items():
                if gated and routed_by_selector(name, job, selectors):
                    continue
                if "uses" in job or not hosted_only(job.get("runs-on")):
                    report.line("FAIL", "runner-not-github-hosted", f"{rel} job {shown(str(name))}")

    files = _tracked_files(root)
    if files:
        proc = subprocess.run(
            ["bash", str(SCAN_SECRETS), *map(str, files)], capture_output=True, text=True, check=False
        )
        if proc.returncode == 2:
            report.line("FAIL", "secret-scan-error", "an input could not be read")
        for hit in proc.stdout.splitlines():
            kind, _, file = hit.partition(" ")
            report.line("FAIL", "secret-in-tree", f"{kind} {shown(Path(file).relative_to(root).as_posix())}")
        if proc.returncode == 0:
            report.line("PASS", "secret-in-tree")


def _tracked_files(root: Path) -> list[Path]:
    git = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, check=False)
    if git.returncode == 0:
        return [root / p for p in git.stdout.split("\0") if p and (root / p).is_file()]
    return [p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts]


def gh_json(args: list[str]) -> object | None:
    proc = subprocess.run(
        [os.environ.get("GH_BIN", "gh"), "api", "--method", "GET", *args], capture_output=True, text=True, check=False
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


def check_environment(repo: str, report: Report) -> None:
    """The flip job is released only after a reviewer approves the environment."""
    env = gh_json([f"repos/{repo}/environments/{ENVIRONMENT}"])
    if not isinstance(env, dict):
        report.line("FAIL", "environment-reviewers", f"environment {ENVIRONMENT} is missing or unreadable")
        return
    for rule in env.get("protection_rules") or []:
        if rule.get("type") == "required_reviewers" and rule.get("reviewers"):
            report.line("PASS", "environment-reviewers")
            return
    report.line("FAIL", "environment-reviewers", f"environment {ENVIRONMENT} has no required reviewers")


def check_issues(repo: str, report: Report) -> None:
    # Fail closed before reading anything: an unset, comments-only or invalid denylist is a config error.
    probe = terms_check("", "probe", require=True)
    if probe.config:
        sys.stderr.write(probe.stderr)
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
            ref = item.get("number") or item.get("id")
            text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
            result = terms_check(text, f"{kind} {ref}", require=True)
            if result.config:
                sys.stderr.write(result.stderr)
                sys.exit(2)
            if result.status == "error":
                clean = False
                report.line("FAIL", "issue-text-matcher-error", f"{kind} {ref}")
            elif result.status == "hits":
                clean = False
                for hit in result.hits:
                    report.line("FAIL", "issue-text", hit)
    if clean:
        report.line("PASS", "issue-text")


def fingerprint(repo: str) -> str:
    """Hash of every commit reachable from any ref and of the newest issue and comment edit."""
    revs = subprocess.run(["git", "rev-list", "--all"], capture_output=True, text=True, check=False)
    if revs.returncode != 0:
        print("cannot list history", file=sys.stderr)
        sys.exit(2)
    parts = sorted(revs.stdout.split())
    for path in ("issues", "issues/comments"):
        fields = ["state=all", "sort=updated", "direction=desc", "per_page=1"]
        newest = gh_json([a for f in fields for a in ("-f", f)] + [f"repos/{repo}/{path}"])
        if not isinstance(newest, list):
            print(f"cannot read {path}", file=sys.stderr)
            sys.exit(2)
        parts.append(newest[0].get("updated_at", "") if newest else "")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tree", metavar="DIR")
    parser.add_argument("--runner-gate", default="", metavar="VALUE", help="the variable CI_RUNNER_GATE")
    parser.add_argument("--settings", metavar="OWNER/NAME")
    parser.add_argument("--environment", metavar="OWNER/NAME")
    parser.add_argument("--issues", metavar="OWNER/NAME")
    parser.add_argument("--fingerprint", metavar="OWNER/NAME")
    args = parser.parse_args()
    if args.fingerprint:
        print(fingerprint(args.fingerprint))
        return 0
    if not (args.tree or args.settings or args.environment or args.issues):
        parser.error("give at least one of --tree, --settings, --environment, --issues, --fingerprint")
    report = Report()
    if args.tree:
        check_tree(Path(args.tree), report, args.runner_gate)
    if args.settings:
        check_settings(args.settings, report)
    if args.environment:
        check_environment(args.environment, report)
    if args.issues:
        check_issues(args.issues, report)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
