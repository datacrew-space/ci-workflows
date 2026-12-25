#!/usr/bin/env python3
"""Require the organization's standard licence at the root of a repository.

The standard is this repository's own LICENSE (MIT). A repository's licence must have the same text and
the same copyright holder; only the year, or range of years, may differ. The root `pyproject.toml` and
`package.json` must name the same licence when they name one. Licences in subdirectories are not checked:
vendored code keeps its own.

`configs/license-exceptions.json` lists the repositories that keep another licence, each with a reason.
The list lives here, so a repository cannot exempt itself.

A repository without a licence file fails when it is public. A private one passes: it needs a licence
before it goes public (scripts/check_public_readiness.py). See docs/license.md.

Exit codes: 0 the licence is right, 1 it is missing or different, 2 the exceptions list is unusable.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

TOOLING = Path(__file__).resolve().parents[1]
STANDARD_FILE = TOOLING / "LICENSE"
EXCEPTIONS_FILE = TOOLING / "configs" / "license-exceptions.json"
STANDARD_ID = "MIT"
NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")
# Text an exception's licence file must hold, by SPDX id. Add an id here when an exception needs it.
MARKERS = {"Apache-2.0": ("Apache License", "Version 2.0, January 2004")}
YEARS = re.compile(r"(Copyright \(c\)) \d{4}(?:\s*-\s*\d{4})?(?= )")


class ExceptionsError(Exception):
    """The exceptions list has an entry this check cannot use."""


def load_exceptions(path: Path) -> dict[str, str]:
    """Repository name -> SPDX id of the licence it keeps."""
    kept = {}
    for repo, entry in json.loads(path.read_text(encoding="utf-8")).items():
        if entry.get("license") not in MARKERS or not str(entry.get("reason", "")).strip():
            raise ExceptionsError(f"{repo}: needs a reason and one of these licences: {', '.join(sorted(MARKERS))}")
        kept[repo] = entry["license"]
    return kept


def normalise(text: str) -> str:
    """The text with whitespace collapsed and the copyright year replaced, so only real changes differ."""
    return YEARS.sub(r"\1 YEAR", " ".join(text.split()))


def declared(root: Path) -> dict[str, str]:
    """Root manifest -> the licence it names. A manifest that names none is left out."""
    found = {}
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        value = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("license")
        if isinstance(value, dict):
            value = value.get("text")
        if value:
            found["pyproject.toml"] = value
    package = root / "package.json"
    if package.is_file():
        value = json.loads(package.read_text(encoding="utf-8")).get("license")
        if value:
            found["package.json"] = value
    return found


def check(root: Path, repo: str, exceptions: dict[str, str], *, public: bool) -> list[str]:
    """What is wrong with the licence of the repository at `root`; [] means nothing."""
    expected = exceptions.get(repo, STANDARD_ID)
    path = next((root / name for name in NAMES if (root / name).is_file()), None)
    if path is None:
        return [f"there is no LICENSE file; this repository needs {expected}"] if public else []

    text = path.read_text(encoding="utf-8")
    problems = []
    if expected == STANDARD_ID:
        if normalise(text) != normalise(STANDARD_FILE.read_text(encoding="utf-8")):
            problems.append(f"{path.name} differs from the standard licence (only the copyright year may differ)")
    elif not all(marker in text for marker in MARKERS[expected]):
        problems.append(f"{path.name} is not {expected}, the licence this repository keeps")
    problems += [
        f"{manifest} names the licence {value!r}, not {expected!r}"
        for manifest, value in declared(root).items()
        if value != expected
    ]
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("repo", help="repository name without the owner")
    parser.add_argument("--root", type=Path, default=Path("."), help="root of the checkout")
    parser.add_argument("--public", action="store_true", help="the repository is public, so a licence file is required")
    args = parser.parse_args(argv)
    try:
        exceptions = load_exceptions(EXCEPTIONS_FILE)
    except ExceptionsError as error:
        print(f"check-license: {EXCEPTIONS_FILE.name}: {error}", file=sys.stderr)
        return 2
    problems = check(args.root, args.repo, exceptions, public=args.public)
    for problem in problems:
        print(f"check-license: {problem}", file=sys.stderr)
    if problems:
        print(
            "check-license: copy LICENSE from datacrew-space/ci-workflows, or see docs/license.md for exceptions.",
            file=sys.stderr,
        )
        return 1
    print("check-license: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
