"""No test reads this machine's configuration, and no test writes into the fixtures."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "books"


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.startswith("BOOKKIT_") or name == "SOURCE_DATE_EPOCH":
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


@pytest.fixture
def copy_book(tmp_path: Path) -> Callable[[str], Path]:
    """A fixture book copied under ``tmp_path/books``, so a test may change it."""

    def copy(name: str = "good") -> Path:
        target = tmp_path / "books" / name
        shutil.copytree(FIXTURES / name, target)
        return target

    return copy


def edit(path: Path, old: str, new: str) -> None:
    """Replace ``old`` once in ``path``; fails when ``old`` is not there, so a mutation that
    stopped matching cannot pass as a rule that holds."""
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path.name}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
