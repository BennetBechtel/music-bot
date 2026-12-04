"""The docs must match the code. These fail when one changes without the other.

Each test names the doc section to update; AGENTS.md ("Keeping docs current") has the full map.
"""

import dataclasses
import re
from pathlib import Path

import pytest

from musicbot.config import Settings
from tests.helpers import make_cog

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()

# Markdown files whose links and paths are checked.
DOCS = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    *sorted((ROOT / "docs").rglob("*.md")),
    *sorted((ROOT / ".claude" / "skills").rglob("*.md")),
    *sorted((ROOT / ".claude" / "agents").rglob("*.md")),
]

# Repo paths written in backticks, e.g. `musicbot/sources/spotify.py`.
_REPO_PATH = re.compile(r"`((?:musicbot|tests|docs|scripts|\.forgejo|\.claude)/[\w./*-]*)`")
_LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def _section(markdown: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
    assert match, f"README.md has no '## {heading}' section"
    return match.group(1)


def test_readme_lists_exactly_the_slash_commands() -> None:
    commands = {command.name for command in make_cog().get_app_commands()}
    table = _section(README, "Commands")
    documented = set(re.findall(r"`/([a-z]+)", table))

    assert commands - documented == set(), "add these to the README 'Commands' table"
    assert documented - commands == set(), "remove these from the README 'Commands' table"


def test_readme_documents_every_setting_with_its_default() -> None:
    table = _section(README, "Configuration")
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| ([^|]+?) \|", table, re.M))
    config_source = (ROOT / "musicbot" / "config.py").read_text()

    names = set()
    for field in dataclasses.fields(Settings):
        name = field.name.upper()
        names.add(name)
        assert f'"{name}"' in config_source, f"Settings.{field.name} is not read from {name}"
        assert name in rows, f"add {name} to the README 'Configuration' table"
        if field.default is dataclasses.MISSING:
            expected = "required"
        elif field.default is None:
            expected = "unset"
        else:
            expected = f"`{field.default}`"
        assert rows[name] == expected, f"README default for {name} should be {expected}"

    assert set(rows) - names == set(), "remove these from the README 'Configuration' table"


def test_readme_tree_names_every_module() -> None:
    tree = _section(README, "How it works")
    for module in sorted((ROOT / "musicbot").rglob("*.py")):
        if module.name == "__init__.py":
            continue
        assert module.name in tree, f"add {module.relative_to(ROOT)} to the README tree"


@pytest.mark.parametrize("doc", DOCS, ids=lambda path: str(path.relative_to(ROOT)))
def test_doc_links_and_paths_exist(doc: Path) -> None:
    text = doc.read_text()
    missing = []
    for target in _LINK.findall(text):
        if "://" in target or target.startswith("mailto:"):
            continue
        if not (doc.parent / target).exists():
            missing.append(target)
    for path in _REPO_PATH.findall(text):
        if not any(ROOT.glob(path.rstrip("/"))):
            missing.append(path)
    assert missing == [], f"{doc.relative_to(ROOT)} points to files that don't exist"


def test_decision_records_are_numbered_and_have_a_status() -> None:
    records = sorted((ROOT / "docs" / "decisions").glob("[0-9][0-9][0-9][0-9]-*.md"))
    numbers = [int(record.name[:4]) for record in records]
    assert numbers == list(range(1, len(records) + 1)), "decision numbers must be 0001, 0002, ..."
    for record in records:
        assert re.search(r"^Status: ", record.read_text(), re.M), f"{record.name} needs a Status"
