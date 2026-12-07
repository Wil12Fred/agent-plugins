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
    build(tmp_path, "payments")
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
    build(tmp_path, "payments", skill=skill, facts=facts)
    _, problems = skillcheck.check_tree(tmp_path)
    assert any(expected in problem for problem in problems), problems


def test_citations_are_only_demanded_of_vendor_plugins(tmp_path: Path) -> None:
    """A skill about the machine has no vendor page to cite."""
    build(tmp_path, "elsewhere", facts="# Facts\n")
    assert skillcheck.check_tree(tmp_path) == (1, [])


def test_a_directory_without_a_skill_is_a_finding(tmp_path: Path) -> None:
    """A skill folder that lost its SKILL.md is silently never offered."""
    (tmp_path / "plugins" / "x" / "skills" / "empty").mkdir(parents=True)
    assert "no SKILL.md" in skillcheck.check_tree(tmp_path)[1][0]


def test_links_inside_code_blocks_are_not_links(tmp_path: Path) -> None:
    """An example of markdown is not a reference to a file."""
    build(tmp_path, "payments", skill=GOOD + "\n```\n[x](nowhere.md)\n```\n")
    assert skillcheck.check_tree(tmp_path)[1] == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda s: s.replace("name: sample", "name: Sample_Skill"), "kebab-case"),
        (lambda s: s.replace("Use when sampling.", "Use when x " * 120), "max 1024"),
        (lambda s: s.replace("Use when sampling.", "Use when x " * 70), "budget 700"),
        (lambda s: s.replace("Use when sampling.", "Use when `<id>` arrives."), "< or >"),
        (lambda s: s + "\nline" * 500, "under 500"),
    ],
)
def test_the_vendors_skill_limits_are_enforced(
    tmp_path: Path, change: object, expected: str
) -> None:
    """A skill Claude Code loads today can still fail Codex's validator or its context budget."""
    skill = change(GOOD.replace("sample", "sample"))  # type: ignore[operator]
    build(tmp_path, "elsewhere", skill=skill, facts="# Facts\n")
    _, problems = skillcheck.check_tree(tmp_path)
    assert any(expected in p for p in problems), problems


def _plugin(root: Path, *, short: str = "Short", version: str = "1.0.0", icon: bool = True) -> Path:
    import json

    d = root / "plugins" / "kit"
    (d / ".claude-plugin").mkdir(parents=True)
    (d / ".codex-plugin").mkdir()
    claude = {"name": "kit", "version": "1.0.0", "repository": "https://example.com/r"}
    (d / ".claude-plugin/plugin.json").write_text(json.dumps(claude))
    interface = {"displayName": "Kit", "shortDescription": short}
    if icon:
        (d / "assets").mkdir()
        (d / "assets/icon.png").write_bytes(b"png")
        interface |= {"composerIcon": "./assets/icon.png", "logo": "./assets/icon.png"}
    codex: dict[str, object] = {"name": "kit", "version": version}
    codex |= {"repository": "https://example.com/r", "interface": interface}
    (d / ".codex-plugin/plugin.json").write_text(json.dumps(codex))
    return d


def test_a_conforming_plugin_passes(tmp_path: Path) -> None:
    """Control: both manifests, one version, short interface fields and an icon."""
    assert skillcheck.check_plugin(_plugin(tmp_path)) == []


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"short": "x" * 31}, "shortDescription"),
        ({"version": "2.0.0"}, "(Codex)"),
        ({"icon": False}, "composerIcon"),
    ],
)
def test_each_plugin_rule_refuses(tmp_path: Path, kwargs: dict[str, object], expected: str) -> None:
    """Codex's listing limits and a version that drifted between the two manifests."""
    problems = skillcheck.check_plugin(_plugin(tmp_path, **kwargs))  # type: ignore[arg-type]
    assert any(expected in p for p in problems), problems


def test_a_marketplace_entry_does_not_repeat_the_version(tmp_path: Path) -> None:
    """plugin.json wins anyway; a second copy only drifts."""
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin/marketplace.json").write_text(
        '{"plugins": [{"name": "a", "version": "1"}, {"name": "b"}]}'
    )
    assert skillcheck.check_marketplace(tmp_path) == [
        f"{tmp_path}/.claude-plugin/marketplace.json: a repeats a version"
    ]


def test_a_plugin_without_a_version_or_with_broken_json_is_reported(tmp_path: Path) -> None:
    """No version leaves the bump-to-update rule nothing to compare; bad JSON is a finding."""
    import json

    d = _plugin(tmp_path)
    data = json.loads((d / ".claude-plugin/plugin.json").read_text())
    del data["version"]
    (d / ".claude-plugin/plugin.json").write_text(json.dumps(data))
    assert any("no version" in p for p in skillcheck.check_plugin(d))
    (d / ".codex-plugin/plugin.json").write_text("{,")
    assert any("not readable JSON" in p for p in skillcheck.check_plugin(d))


def test_an_icon_outside_the_plugin_is_refused(tmp_path: Path) -> None:
    """Codex copies the plugin's folder: a logo pointing outside it is missing once installed."""
    import json

    d = _plugin(tmp_path)
    (tmp_path / "plugins" / "other.png").write_bytes(b"png")
    data = json.loads((d / ".codex-plugin/plugin.json").read_text())
    data["interface"]["logo"] = "../other.png"
    (d / ".codex-plugin/plugin.json").write_text(json.dumps(data))
    assert any("outside the plugin" in p for p in skillcheck.check_plugin(d))


def test_a_codex_only_plugin_is_still_checked(tmp_path: Path) -> None:
    """A plugin with one manifest must not escape the check because it lacks the other."""
    (tmp_path / "plugins" / "solo" / ".codex-plugin").mkdir(parents=True)
    _, problems = skillcheck.check_tree(tmp_path)
    assert any("needs .claude-plugin" in p for p in problems)
