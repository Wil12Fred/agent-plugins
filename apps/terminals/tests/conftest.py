"""No test reads this machine's configuration, and none inherits another's."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from terminals import config


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.startswith("TERMINALS_") or name == config.OLD_INBOX_HOME:
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)  # the entry point reads a .env from here
    config.use(config.load)
