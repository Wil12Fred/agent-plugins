"""Tests for the last-good EDID helper shipped with the monitor-wake skill.

The script is a standalone file (a skill's `scripts/` travels by copy), so it is
loaded by path rather than imported from a package. sysfs and debugfs are faked
as directories; the kernel's reaction to an override is not tested here.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/linux-monitor-wake-edid/scripts/edid_last_good.py"
)


def _load() -> ModuleType:
    """Compile the source on every run, for the reason given in test_webapp_launch."""
    import importlib.util

    spec = importlib.util.spec_from_loader("edid_last_good", loader=None, origin=str(SCRIPT))
    assert spec
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(SCRIPT)
    sys.modules["edid_last_good"] = module
    exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), module.__dict__)
    return module


elg: Any = _load()


def _sealed(body: bytes) -> bytes:
    return body + bytes([-sum(body) % 256])


def make_edid(serial: int, extensions: int = 1) -> bytes:
    base = elg.HEADER + bytes([serial]) + bytes(117) + bytes([extensions])
    return _sealed(base) + b"".join(_sealed(bytes([2]) + bytes(126)) for _ in range(extensions))


GOOD = make_edid(1)
OTHER = make_edid(2)


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    drm, debugfs = tmp_path / "drm", tmp_path / "dri"
    connector = drm / "card1-DP-3"
    connector.mkdir(parents=True)
    (connector / "status").write_text("connected\n")
    (connector / "edid").write_bytes(GOOD)
    override = debugfs / "1" / "DP-3" / "edid_override"
    override.parent.mkdir(parents=True)
    override.write_bytes(b"")
    return drm, debugfs, connector, override


def test_a_whole_edid_is_valid() -> None:
    """The control: without it, a check that refuses everything would pass below."""
    assert elg.valid(GOOD)
    assert elg.valid(make_edid(1, extensions=0))


@pytest.mark.parametrize(
    "edid",
    [
        b"",
        bytes(256),
        b"\x01" + GOOD[1:],
        GOOD[:128],
        GOOD[:200] + b"\xaa" + GOOD[201:],
    ],
    ids=["empty", "zeros", "corrupt-header", "missing-extension", "bad-checksum"],
)
def test_a_damaged_edid_is_never_held(edid: bytes, tree: tuple[Path, ...]) -> None:
    """Holding a damaged copy would make the 640x480 fallback permanent."""
    drm, debugfs, connector, override = tree
    (connector / "edid").write_bytes(edid)
    held: dict[str, bytes] = {}
    elg.sync(held, False, drm, debugfs)
    assert held == {}
    assert override.read_bytes() == b""


def test_a_good_edid_is_held(tree: tuple[Path, ...]) -> None:
    drm, debugfs, _, override = tree
    held: dict[str, bytes] = {}
    elg.sync(held, False, drm, debugfs)
    assert override.read_bytes() == GOOD


def test_dry_run_writes_nothing(tree: tuple[Path, ...]) -> None:
    drm, debugfs, _, override = tree
    elg.sync({}, True, drm, debugfs)
    assert override.read_bytes() == b""


def test_a_disconnected_output_is_left_alone(tree: tuple[Path, ...]) -> None:
    drm, debugfs, connector, override = tree
    (connector / "status").write_text("disconnected\n")
    elg.sync({}, False, drm, debugfs)
    assert override.read_bytes() == b""


@pytest.mark.parametrize("wire", [b"", bytes(128), b"\x01" + GOOD[1:128], GOOD[:128]])
def test_the_copy_survives_a_bad_or_equal_answer(
    wire: bytes, tree: tuple[Path, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure this exists for: the waking monitor answers with garbage."""
    drm, debugfs, _, override = tree
    held: dict[str, bytes] = {}
    elg.sync(held, False, drm, debugfs)
    monkeypatch.setattr(elg, "read_wire", lambda _: wire)
    elg.sync(held, False, drm, debugfs)
    assert held == {"card1-DP-3": GOOD}
    assert override.read_bytes() == GOOD


def test_a_different_monitor_replaces_the_copy(
    tree: tuple[Path, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy kept for the wrong monitor would offer modes it may not support."""
    drm, debugfs, connector, override = tree
    held: dict[str, bytes] = {}
    elg.sync(held, False, drm, debugfs)
    monkeypatch.setattr(elg, "read_wire", lambda _: OTHER[:128])
    (connector / "edid").write_bytes(OTHER)  # what the re-probe would expose
    original = Path.write_text

    def keep_connected(self: Path, text: str, *args: Any, **kwargs: Any) -> int:
        """sysfs takes "detect" as a command; a plain file would store it."""
        if self == connector / "status":
            assert text == "detect"
            assert override.read_bytes() == b"reset"
            return len(text)
        return original(self, text, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", keep_connected)
    elg.sync(held, False, drm, debugfs)
    assert override.read_bytes() == OTHER


def test_clear_resets_every_output(tree: tuple[Path, ...]) -> None:
    drm, debugfs, _, override = tree
    elg.clear(drm, debugfs)
    assert override.read_bytes() == b"reset"


def test_an_unknown_option_is_refused() -> None:
    """A mistyped --dry-run must not start writing."""
    assert elg.main(["--dryrun"]) == 2

