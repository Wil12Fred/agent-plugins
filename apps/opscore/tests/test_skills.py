"""What a skill's file says of it, and which folders are looked in."""

from __future__ import annotations

from pathlib import Path

from opscore import skills


def _skill(folder: Path, name: str, text: str) -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(text, encoding="utf-8")


def test_a_description_over_several_lines_is_one(tmp_path: Path) -> None:
    """Most are written folded: reading one line gave ``>`` as the description."""
    _skill(tmp_path, "b", "---\nname: other\ndescription: >\n  Use when\n  asked.\nx: 1\n---\nBody")
    _skill(tmp_path, "a", '---\ndescription: "Quoted: yes"\nuser-invocable: false\n---\n')
    _skill(tmp_path, "c", "no header: here\n")
    (tmp_path / "empty").mkdir()
    found = list(skills.in_folder(tmp_path))
    assert [(s.name, s.description, s.by_person) for s in found] == [
        ("a", "Quoted: yes", False),
        ("b", "Use when asked.", True),
        ("c", "", True),
    ]
    assert list(skills.in_folder(tmp_path / "nowhere")) == []


def test_looks_up_to_the_repository_and_no_further(tmp_path: Path) -> None:
    inner = tmp_path / "repo" / "pkg" / "src"
    inner.mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    assert skills.up_to_repository(inner) == [inner, inner.parent, tmp_path / "repo"]
    alone = tmp_path / "alone"
    alone.mkdir()
    assert skills.up_to_repository(alone) == [alone]
