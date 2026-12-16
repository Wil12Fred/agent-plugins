"""What the dump checker reports, and what it leaves alone."""

from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/reviewing-an-interface/scripts/ui_dump_check.py"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ui_dump_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()


def node(bounds: str, inside: str = "", **given: str) -> str:
    said = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in given.items())
    return f'<node bounds="{bounds}" {said}>{inside}</node>'


def found(*nodes: str) -> list[str]:
    said: list[str] = check.findings(ET.fromstring(f"<hierarchy>{''.join(nodes)}</hierarchy>"), 320)
    return said


def test_a_small_or_unnamed_control_is_reported_and_a_good_one_is_not() -> None:
    """Rule: 48 dp and a name. At 320 dpi one dp is two pixels: 96 px is enough, 80 is not."""
    good = node("[0,0][96,96]", clickable="true", content_desc="Send")
    assert found(good) == []
    [small] = found(node("[0,0][96,80]", clickable="true", content_desc="Send"))
    assert "48x40 dp" in small
    [unnamed] = found(node("[0,0][96,96]", clickable="true"))
    assert unnamed.startswith("no name")


def test_a_name_may_be_inside_and_what_cannot_be_pressed_is_left_alone() -> None:
    """Rule: a button named by its text has a name; a small label or a disabled one is no target."""
    inside = node("[0,0][9,9]", text="Save")
    assert found(node("[0,0][96,96]", inside, clickable="true")) == []
    assert found(node("[0,0][9,9]", clickable="true", enabled="false")) == []


def test_two_controls_of_one_name_are_told() -> None:
    twice = [node("[0,0][96,96]", clickable="true", text="Open")] * 2
    assert found(*twice) == ["same name 2 times: 'Open'"]


@pytest.mark.parametrize(
    ("one", "other", "ratio"),
    [("#000000", "#ffffff", 21.0), ("#fff", "#ffffff", 1.0), ("#767676", "#ffffff", 4.54)],
)
def test_the_contrast_is_the_published_one(one: str, other: str, ratio: float) -> None:
    """Rule: known ratios, whichever colour comes first."""
    assert round(check.contrast(one, other), 2) == ratio == round(check.contrast(other, one), 2)


def test_the_exit_code_tells_clean_from_found_from_unreadable(tmp_path: Path) -> None:
    """Rule: an unreadable dump is never a clean one. What `adb` prints after it is ignored."""
    dump = tmp_path / "screen.xml"
    good = node("[0,0][96,96]", clickable="true", text="Send")
    dump.write_text(f"<hierarchy>{good}</hierarchy>UI hierchary dumped to: /dev/tty")
    assert check.main([str(dump), "--density", "320"]) == 0
    assert check.main([str(dump), "--density", "640"]) == 1
    dump.write_text("ERROR: could not get idle state.")
    assert check.main([str(dump), "--density", "320"]) == 2
