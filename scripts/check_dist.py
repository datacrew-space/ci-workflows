#!/usr/bin/env python3
"""Check the built files of a Python package before they are uploaded to PyPI.

Usage:
    check_dist.py DIST_DIR [--tag TAG]

DIST_DIR must hold exactly one sdist (`.tar.gz`) and at least one wheel, all with the same project name
and version in their metadata. No dependency may be a direct URL, which PyPI rejects. With --tag, the
tag must be exactly `v` plus that version. The name and version come from the built files, so nothing
here is specific to one repository.

Appends `name=` and `version=` to the file named by GITHUB_OUTPUT (prints them when that is unset).
Exit: 0 fine, 1 a check failed, 2 the files cannot be read. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tarfile
import zipfile
from email.message import Message
from email.parser import BytesParser
from pathlib import Path

# Both values reach GITHUB_OUTPUT, so a line break or any other unexpected character is refused.
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.!+_-]*")


class DistError(Exception):
    """The built files break one of the rules above."""


class UnreadableDistError(Exception):
    """A built file is damaged or has no package metadata."""


def wheel_metadata(path: Path) -> bytes:
    with zipfile.ZipFile(path) as wheel:
        found = [n for n in wheel.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)]
        if len(found) != 1:
            raise UnreadableDistError(f"{path.name}: expected one .dist-info/METADATA, found {len(found)}")
        return wheel.read(found[0])


def sdist_metadata(path: Path) -> bytes:
    with tarfile.open(path, "r:gz") as sdist:
        found = [m for m in sdist.getmembers() if m.isfile() and re.fullmatch(r"[^/]+/PKG-INFO", m.name)]
        if len(found) != 1:
            raise UnreadableDistError(f"{path.name}: expected one top-level PKG-INFO, found {len(found)}")
        member = sdist.extractfile(found[0])
        assert member is not None  # isfile() was checked above
        return member.read()


def read_metadata(path: Path) -> Message:
    try:
        raw = wheel_metadata(path) if path.suffix == ".whl" else sdist_metadata(path)
    except (OSError, EOFError, zipfile.BadZipFile, tarfile.TarError) as exc:
        raise UnreadableDistError(f"{path.name}: cannot be read ({type(exc).__name__})") from exc
    return BytesParser().parsebytes(raw, headersonly=True)


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def check(dist: Path, tag: str | None) -> tuple[str, str]:
    """(project name, version) of the files in `dist`; raises DistError when a rule is broken."""
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    if not wheels or len(sdists) != 1:
        raise DistError(f"expected one sdist and at least one wheel, found {len(sdists)} and {len(wheels)}")
    seen: dict[tuple[str, str], str] = {}
    for path in [*wheels, *sdists]:
        metadata = read_metadata(path)
        name, version = metadata.get("Name", ""), metadata.get("Version", "")
        if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
            raise DistError(f"{path.name}: the metadata has no valid name and version")
        for requirement in metadata.get_all("Requires-Dist", []):
            # The marker after `;` may hold any text; the URL form is `name @ url` before it.
            if "@" in requirement.split(";", 1)[0]:
                project = re.split(r"[\s\[@]", requirement.strip(), maxsplit=1)[0]
                raise DistError(f"{path.name}: dependency {project!r} is a direct URL, which PyPI rejects")
        seen.setdefault((canonical(name), version), name)
    if len(seen) != 1:
        raise DistError(f"the files disagree on name or version: {sorted(seen)}")
    ((_, version), name) = next(iter(seen.items()))
    if tag is not None and tag != f"v{version}":
        raise DistError(f"tag {tag!r} does not match the built version; expected 'v{version}'")
    return name, version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check built Python distributions before upload.")
    parser.add_argument("dist", type=Path)
    parser.add_argument("--tag", help="release tag that must equal v<version>")
    args = parser.parse_args(argv)
    try:
        name, version = check(args.dist, args.tag)
    except DistError as exc:
        print(f"::error::{exc}")
        return 1
    except UnreadableDistError as exc:
        print(f"::error::{exc}")
        return 2
    lines = f"name={name}\nversion={version}\n"
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(lines)
        print(f"{name} {version}: the built files are fit to upload")
    else:
        sys.stdout.write(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
