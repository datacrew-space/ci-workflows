#!/usr/bin/env python3
"""Generate `.agents/primitives.json`, the index of a parent repository's reusable primitives.

Standard library only. Run as `python3 -I scripts/build_primitives.py [--root DIR] [--write | --check]`.

The index is built from what the repository already declares, never from hand-written entries:

  workflow  each `.github/workflows/*.yml` with a `workflow_call:` trigger
  action    each `actions/*/action.yml`
  hook      each `- id:` in `.pre-commit-hooks.yaml`
  skill     each `skills/*/SKILL.md`
  agent     each `.agents/agents/*.md` and `agents/*.md` (a `README.md` is not an agent)
  script    each `scripts/*.py` and `scripts/*.sh` (not `test_*` or `_*`) that opens with a description

With no flag the index goes to stdout, `--write` writes the file and `--check` exits 1 when the file
differs from what would be written. A source that cannot be read, or that has no summary, stops the run
with its path (exit 2), so its author adds one instead of shipping an empty entry.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

INDEX_PATH = Path(".agents") / "primitives.json"
VERSION = 1
KINDS = ("action", "agent", "hook", "script", "skill", "workflow")

WORKFLOW_USE = "uses: <repo>/.github/workflows/{file}@<sha>"
ACTION_USE = "uses: <repo>/{path}@<sha>"
HOOK_USE = "pre-commit config entry: repo: <repo>, rev: <sha>, hooks: [{{id: {id}}}]"
SKILL_USE = "read the skill; its steps run from a checkout of the parent at the pinned commit"
AGENT_USE = "layered: parent text is the base, the child adds an addendum"
SCRIPT_USE = "run {path} from a checkout of the parent at the pinned commit"

GENERIC_LEAD = re.compile(r"^A reusable workflow\.\s+")
SENTENCE_END = re.compile(r"(?<=\S)\.\s+(?=[A-Z])")


class PrimitivesError(Exception):
    """A source file cannot be indexed: unreadable, ambiguous or without a summary."""


def read_text(path: Path) -> str:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PrimitivesError(f"{path}: cannot read: {exc}") from exc
    return text.replace("\r\n", "\n")


def first_sentence(text: str) -> str:
    """The first sentence of `text` with its whitespace collapsed (empty when `text` is blank)."""
    collapsed = " ".join(text.split())
    match = SENTENCE_END.search(collapsed)
    return collapsed[: match.start() + 1] if match else collapsed


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def frontmatter(path: str, text: str) -> dict[str, str]:
    """The single-line `key: value` pairs of a leading `---` block."""
    lines = text.split("\n")
    if lines[0] != "---":
        raise PrimitivesError(f"{path}: no frontmatter (the file must start with a --- line)")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise PrimitivesError(f"{path}: frontmatter is not closed by a --- line") from None
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        match = re.fullmatch(r"([A-Za-z_][\w-]*):[ \t]*(.*)", line)
        if match:
            key, value = match.group(1), match.group(2).strip()
            if key in fields:
                raise PrimitivesError(f"{path}: frontmatter key {key!r} appears twice")
            if value in ("|", ">", "|-", ">-", "|+", ">+"):
                raise PrimitivesError(f"{path}: frontmatter {key!r} must be a single line")
            fields[key] = unquote(value)
    return fields


def required_field(path: str, fields: dict[str, str], key: str) -> str:
    value = fields.get(key, "")
    if not value:
        raise PrimitivesError(f"{path}: frontmatter has no {key!r}")
    return value


def header_comment(text: str) -> str:
    """The leading block of `#` comment lines (after a shebang) as plain lines, blank `#` lines kept."""
    lines = text.split("\n")
    if lines and lines[0].startswith("#!"):
        lines = lines[1:]
    block: list[str] = []
    for line in lines:
        if not line.startswith("#"):
            break
        block.append(line[1:][1:] if line.startswith("# ") else line[1:])
    return "\n".join(block)


def describe_comment(block: str, drop: re.Pattern[str] | None = None) -> str:
    """First sentence of the description in a header comment, skipping `Usage:`/`Env:` lines.

    Lines indented in the comment continue the usage text and are skipped with it. `drop` removes a
    generic opening that says nothing, such as "A reusable workflow.", before the sentence is cut.
    """
    kept: list[str] = []
    for line in block.split("\n"):
        if line.strip() == "":
            if kept:
                break
            continue
        if line.startswith((" ", "\t", "Usage:", "Env:")):
            continue
        kept.append(line)
    paragraph = " ".join(kept)
    if drop is not None:
        paragraph = drop.sub("", paragraph, count=1)
    return first_sentence(paragraph)


def item(name: str, kind: str, path: str, summary: str, use: str) -> dict[str, str]:
    if not summary:
        raise PrimitivesError(f"{path}: no summary (add a description at the top of the file)")
    return {"name": name, "kind": kind, "path": path, "summary": summary, "use": use}


def workflow_items(root: Path) -> list[dict[str, str]]:
    items = []
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        text = read_text(path)
        rel = path.relative_to(root).as_posix()
        on_lines = re.search(r"^on:[ \t]*(.*)\n((?:[ \t].*\n|[ \t]*\n)*)", text + "\n", re.M)
        if on_lines is None:
            raise PrimitivesError(f"{rel}: no top-level `on:` key")
        if on_lines.group(1).strip():
            if "workflow_call" in on_lines.group(1):
                raise PrimitivesError(f"{rel}: write `on:` as a block so `workflow_call:` can be found")
            continue
        if not re.search(r"^  workflow_call[ \t]*:", on_lines.group(2), re.M):
            continue
        name_match = re.search(r"^name:[ \t]*(.+?)[ \t]*$", text, re.M)
        if name_match is None:
            raise PrimitivesError(f"{rel}: no top-level `name:`")
        summary = unquote(name_match.group(1))
        after_name = text[name_match.end() :].lstrip("\n")
        header = describe_comment(header_comment(after_name), drop=GENERIC_LEAD)
        if header:
            summary = f"{summary} - {header}"
        items.append(item(path.stem, "workflow", rel, summary, WORKFLOW_USE.format(file=path.name)))
    return items


def action_items(root: Path) -> list[dict[str, str]]:
    items = []
    for path in sorted((root / "actions").glob("*/action.yml")):
        rel = path.relative_to(root).as_posix()
        match = re.search(r"^description:[ \t]*(.+?)[ \t]*$", read_text(path), re.M)
        summary = first_sentence(unquote(match.group(1))) if match else ""
        folder = path.parent
        use = ACTION_USE.format(path=folder.relative_to(root).as_posix())
        items.append(item(folder.name, "action", rel, summary, use))
    return items


def hook_items(root: Path) -> list[dict[str, str]]:
    path = root / ".pre-commit-hooks.yaml"
    if not path.is_file():
        return []
    rel = path.relative_to(root).as_posix()
    entries: list[tuple[str, list[str]]] = []
    for line in read_text(path).split("\n"):
        match = re.fullmatch(r"- id:[ \t]*(\S+)[ \t]*", line)
        if match:
            entries.append((match.group(1), []))
        elif entries and line.startswith("  "):
            entries[-1][1].append(line)
    if sum(1 for line in read_text(path).split("\n") if line.startswith("- id:")) != len(entries):
        raise PrimitivesError(f"{rel}: a `- id:` line is not of the form `- id: <hook-id>`")
    items = []
    for hook_id, body in entries:
        names = [m.group(1) for line in body if (m := re.fullmatch(r"  name:[ \t]*(.+?)[ \t]*", line))]
        if len(names) > 1:
            raise PrimitivesError(f"{rel}: hook {hook_id!r} has more than one `name:`")
        summary = unquote(names[0]) if names else ""
        items.append(item(hook_id, "hook", rel, summary, HOOK_USE.format(id=hook_id)))
    return items


def markdown_items(root: Path, kind: str, paths: list[Path], use: str) -> list[dict[str, str]]:
    items = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        fields = frontmatter(rel, read_text(path))
        name = required_field(rel, fields, "name")
        summary = first_sentence(required_field(rel, fields, "description"))
        items.append(item(name, kind, rel, summary, use))
    return items


def skill_items(root: Path) -> list[dict[str, str]]:
    return markdown_items(root, "skill", sorted(root.glob("skills/*/SKILL.md")), SKILL_USE)


def agent_items(root: Path) -> list[dict[str, str]]:
    paths = sorted(root.glob(".agents/agents/*.md")) + sorted(root.glob("agents/*.md"))
    return markdown_items(root, "agent", [p for p in paths if p.name != "README.md"], AGENT_USE)


def script_summary(path: Path, rel: str) -> str:
    text = read_text(path)
    if path.suffix == ".py":
        try:
            doc = ast.get_docstring(ast.parse(text, filename=rel))
        except SyntaxError as exc:
            raise PrimitivesError(f"{rel}: cannot parse: {exc}") from exc
        return describe_comment(doc or "")
    return describe_comment(header_comment(text))


def script_items(root: Path) -> list[dict[str, str]]:
    items = []
    for path in sorted((root / "scripts").glob("*")):
        if path.suffix not in (".py", ".sh") or path.name.startswith(("test_", "_")):
            continue
        rel = path.relative_to(root).as_posix()
        items.append(item(path.name, "script", rel, script_summary(path, rel), SCRIPT_USE.format(path=rel)))
    return items


def build(root: Path) -> str:
    """The text of `.agents/primitives.json` for the repository at `root`."""
    items = [
        *workflow_items(root),
        *action_items(root),
        *hook_items(root),
        *skill_items(root),
        *agent_items(root),
        *script_items(root),
    ]
    seen: set[tuple[str, str]] = set()
    for entry in items:
        key = (entry["kind"], entry["name"])
        if key in seen:
            raise PrimitivesError(f"{entry['path']}: two {entry['kind']} primitives are named {entry['name']!r}")
        seen.add(key)
    items.sort(key=lambda entry: (entry["kind"], entry["name"]))
    return json.dumps({"version": VERSION, "items": items}, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def diff_hint(committed: str, fresh: str) -> str:
    old, new = committed.split("\n"), fresh.split("\n")
    for number, (a, b) in enumerate(zip(old, new, strict=False), start=1):
        if a != b:
            return f"first difference at line {number}"
    return f"line count differs ({len(old) - 1} committed, {len(new) - 1} generated)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate .agents/primitives.json.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write the index file")
    mode.add_argument("--check", action="store_true", help="exit 1 when the index file is stale")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        fresh = build(root)
    except PrimitivesError as exc:
        print(f"build_primitives: {exc}", file=sys.stderr)
        return 2
    target = root / INDEX_PATH
    if args.write:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(fresh.encode("utf-8"))
        return 0
    if args.check:
        try:
            committed = read_text(target)
        except PrimitivesError as exc:
            print(
                f"build_primitives: {INDEX_PATH.as_posix()} is stale or missing ({exc}); run --write", file=sys.stderr
            )
            return 1
        if committed != fresh:
            print(
                f"build_primitives: {INDEX_PATH.as_posix()} is stale ({diff_hint(committed, fresh)}); "
                "run python3 -I scripts/build_primitives.py --write",
                file=sys.stderr,
            )
            return 1
        return 0
    sys.stdout.buffer.write(fresh.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
