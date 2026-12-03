"""No test reads this machine's configuration or sessions, types, or runs codex."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import terminals
import terminals.config

from codex_sessions import config, drive


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.startswith(("CODEX_", "TERMINALS_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)  # the entry point reads a .env from here
    config.use(config.load)
    terminals.config.use(terminals.config.load)

    def refuse(*args: Any, **_: Any) -> Any:
        raise AssertionError(f"a unit test reached the machine: {args!r}")

    for name in ("send", "interrupt", "terminate"):
        monkeypatch.setattr(terminals, name, refuse)
    monkeypatch.setattr(drive, "_execute", refuse)
