"""Inventory: what the plugin ships is what its documentation says it ships.

Each test names the rule it enforces.

The counts in the READMEs and the marketplace entry were checked by nothing, and
they drifted: the repository README said "five skills" while seven shipped. An
agent choosing whether to install the plugin reads those sentences, not the
directory, so a stale count is a wrong answer delivered with confidence.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]

WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip


def skills() -> list[Path]:
    return sorted(p.parent for p in (PLUGIN / "skills").glob("*/SKILL.md"))


def agents() -> list[Path]:
    return sorted((PLUGIN / "agents").glob("*.md"))


def frontmatter(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, f"{path} has no frontmatter block"
    return match.group(1)


def field(block: str, name: str) -> str:
    """The value of a top-level YAML field, folded scalars (`>`) joined to one line."""
    match = re.search(rf"^{name}:[ \t]*(.*?)(?=^\S|\Z)", block, re.M | re.S)
    assert match, f"no `{name}:` field"
    value = match.group(1).strip()
    if value.startswith(">"):
        value = value[1:]
    return " ".join(value.split())


def counted(text: str, noun: str) -> list[int]:
    """Every count stated as `<number> <noun>`, in digits or in words."""
    pattern = rf"\b(\d+|{'|'.join(WORDS)})\*{{0,2}}\s+\*{{0,2}}{noun}\b"
    return [int(n) if n.isdigit() else WORDS[n.lower()] for n in re.findall(pattern, text, re.I)]


# --------------------------------------------------------------------------- #
# Counts
# --------------------------------------------------------------------------- #


def test_the_inventory_is_not_empty() -> None:
    """Control: a glob that matched nothing would make every count test vacuous."""
    assert len(skills()) >= 1
    assert len(agents()) >= 1


def test_the_plugin_readme_states_the_shipped_skill_and_subagent_counts() -> None:
    """Rule: the plugin README's counts match the directories it describes."""
    text = (PLUGIN / "README.md").read_text(encoding="utf-8")

    assert set(counted(text, "skills")) == {len(skills())}
    assert set(counted(text, "subagents")) == {len(agents())}


def test_the_plugin_readme_table_lists_every_skill_and_subagent() -> None:
    """Rule: a skill or subagent missing from the README table is one nobody is told about."""
    text = (PLUGIN / "README.md").read_text(encoding="utf-8")

    for skill in skills():
        assert f"| `{skill.name}` |" in text, f"{skill.name} missing from the README table"
    for agent in agents():
        assert f"| `@agent-{agent.stem}` |" in text, f"{agent.stem} missing from the README table"


def test_the_marketplace_entry_states_the_shipped_counts() -> None:
    """Rule: the marketplace description is the first thing an installer reads; it must be true."""
    manifest = REPO / ".claude-plugin" / "marketplace.json"
    if not manifest.exists():
        pytest.skip("plugin extracted from its marketplace repository; nothing to compare")
    entry = next(
        p for p in json.loads(manifest.read_text(encoding="utf-8"))["plugins"]
        if p["name"] == "agent-toolkit"
    )  # fmt: skip

    assert set(counted(entry["description"], "skills")) == {len(skills())}
    assert set(counted(entry["description"], "subagents")) == {len(agents())}


@pytest.mark.parametrize("doc", ["README.md", "AGENTS.md"])
def test_the_repository_docs_state_the_shipped_counts(doc: str) -> None:
    """Rule: the repository-level layout descriptions agree with the plugin they describe."""
    path = REPO / doc
    if not path.exists():
        pytest.skip(f"plugin extracted from its repository; no {doc} to compare")
    text = path.read_text(encoding="utf-8")

    assert set(counted(text, "subagents")) == {len(agents())}
    # The workstation plugin's skills are counted in the same files; only the
    # toolkit's figure has to match, so require it to be among those stated.
    assert len(skills()) in counted(text, "skills")


def test_a_wrong_count_is_detected() -> None:
    """Control: the counter reads both spellings, or the tests above prove nothing."""
    assert counted("Seven skills and two subagents", "skills") == [7]
    assert counted("├── skills/   8 skills — SKILL.md", "skills") == [8]
    assert counted("five **skills**, two **subagents**", "subagents") == [2]
    assert counted("skills about seven things", "skills") == []


# --------------------------------------------------------------------------- #
# Shape
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("skill", skills(), ids=lambda p: p.name)
def test_a_skill_is_named_after_its_folder_and_says_when_not_to_use_it(skill: Path) -> None:
    """Rule: the description is a router, and the "do not use" clause is the one that resolves
    overlaps between neighbours (see authoring-skills-and-subagents)."""
    block = frontmatter(skill / "SKILL.md")

    assert field(block, "name") == skill.name
    assert re.search(r"\bdo not use\b", field(block, "description"), re.I)


@pytest.mark.parametrize("agent", agents(), ids=lambda p: p.stem)
def test_a_subagent_is_named_after_its_file_and_says_when_not_to_use_it(agent: Path) -> None:
    """Rule: same router discipline for subagents, which compete with every skill."""
    block = frontmatter(agent)

    assert field(block, "name") == agent.stem
    assert re.search(r"\bdo not use\b", field(block, "description"), re.I)


def test_the_design_reviewer_has_no_write_tools_and_claims_nothing_the_runtime_ignores() -> None:
    """Rule: only what Claude Code enforces for a PLUGIN agent may be claimed — tools and
    disallowedTools. permissionMode is ignored for plugin agents, so it must not be set."""
    block = frontmatter(PLUGIN / "agents" / "design-reviewer.md")
    tools = {t.strip() for t in field(block, "tools").split(",")}

    assert "permissionMode" not in block
    assert not tools & {"Write", "Edit", "NotebookEdit"}
    assert {"Write", "Edit"} <= {t.strip() for t in field(block, "disallowedTools").split(",")}


# --------------------------------------------------------------------------- #
# Links inside the design-patterns skill
# --------------------------------------------------------------------------- #

DESIGN = PLUGIN / "skills" / "design-patterns"
LINK = re.compile(r"\]\(([^)\s]+\.md)(?:#([\w-]+))?\)|\]\(#([\w-]+)\)")


def anchors(path: Path) -> set[str]:
    return set(re.findall(r'<a id="([\w-]+)"></a>', path.read_text(encoding="utf-8"))) | {
        re.sub(r"[^\w\- ]", "", h).strip().lower().replace(" ", "-")
        for h in re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
    }


def test_every_rule_id_link_in_the_design_skill_resolves() -> None:
    """Rule: the profile is only usable if each rule's catalog link lands on an entry.

    A renamed anchor fails silently in a browser — the page opens at the top — so
    without this the profile would point at nothing and look fine.
    """
    checked = 0
    for doc in [DESIGN / "SKILL.md", *sorted((DESIGN / "references").glob("*.md"))]:
        for target, anchor, local in LINK.findall(doc.read_text(encoding="utf-8")):
            dest = doc if local else (doc.parent / target)
            assert dest.exists(), f"{doc.name}: link to missing {target}"
            if anchor or local:
                assert (anchor or local) in anchors(dest), f"{doc.name}: #{anchor or local}"
            checked += 1

    assert checked > 50, "the link pattern matched almost nothing; the test is not measuring"


def test_a_broken_anchor_would_be_caught(tmp_path: Path) -> None:
    """Control: the anchor check fails on a link whose target entry does not exist."""
    page = tmp_path / "catalog.md"
    page.write_text('<a id="srp"></a>\n### S\n', encoding="utf-8")

    assert "srp" in anchors(page)
    assert "ocp" not in anchors(page)
