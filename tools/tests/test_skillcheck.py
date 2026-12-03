"""The skill gate: each rule is shown to fail, with a control that passes."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import skillcheck  # noqa: E402

GOOD = """---
name: sample
description: >
  Use when sampling. Do not use for anything else.
---

See [facts](references/facts.md).
"""
FACTS = "# Facts\n\n## Sources (read on 2026-01-02)\n\n- <https://example.com>\n"


def build(root: Path, plugin: str, *, skill: str = GOOD, facts: str | None = FACTS) -> None:
    directory = root / "plugins" / plugin / "skills" / "sample"
    (directory / "references").mkdir(parents=True)
    (directory / "SKILL.md").write_text(skill, encoding="utf-8")
    if facts is not None:
        (directory / "references" / "facts.md").write_text(facts, encoding="utf-8")


def test_a_complete_cited_skill_passes(tmp_path: Path) -> None:
    """Control: the gate is not one that always refuses."""
    build(tmp_path, "integrations")
    assert skillcheck.check_tree(tmp_path) == (1, [])


@pytest.mark.parametrize(
    ("skill", "facts", "expected"),
    [
        (GOOD.replace("name: sample", "name: other"), FACTS, "is not 'sample'"),
        (GOOD.replace("Do not use for anything else.", ""), FACTS, "when not to use"),
        (GOOD.replace("](references/facts.md)", "](references/gone.md)"), FACTS, "broken link"),
        (GOOD.replace("[facts](references/facts.md)", "nothing"), FACTS, "not linked"),
        (GOOD, FACTS.replace(" (read on 2026-01-02)", ""), "no dated Sources"),
        (GOOD, FACTS.replace("https://example.com", "a page"), "no dated Sources"),
        (GOOD, None, "needs a cited reference"),
    ],
)
def test_each_rule_refuses(tmp_path: Path, skill: str, facts: str | None, expected: str) -> None:
    """An uncited or unreachable vendor fact must fail the gate, not merely look odd."""
    build(tmp_path, "integrations", skill=skill, facts=facts)
    _, problems = skillcheck.check_tree(tmp_path)
    assert any(expected in problem for problem in problems), problems


def test_citations_are_only_demanded_of_the_integrations_plugin(tmp_path: Path) -> None:
    """A skill about the machine has no vendor page to cite."""
    build(tmp_path, "elsewhere", facts="# Facts\n")
    assert skillcheck.check_tree(tmp_path) == (1, [])


def test_a_directory_without_a_skill_is_a_finding(tmp_path: Path) -> None:
    """A skill folder that lost its SKILL.md is silently never offered."""
    (tmp_path / "plugins" / "x" / "skills" / "empty").mkdir(parents=True)
    assert "no SKILL.md" in skillcheck.check_tree(tmp_path)[1][0]


def test_links_inside_code_blocks_are_not_links(tmp_path: Path) -> None:
    """An example of markdown is not a reference to a file."""
    build(tmp_path, "integrations", skill=GOOD + "\n```\n[x](nowhere.md)\n```\n")
    assert skillcheck.check_tree(tmp_path)[1] == []
