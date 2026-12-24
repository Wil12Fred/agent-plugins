"""No test reads this machine's configuration, and none reaches a network."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from opscore import rest


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.startswith("MERCADOPAGO_SANDBOX_"):
            monkeypatch.delenv(name)
    for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.chdir(tmp_path)  # the entry point reads a .env from here

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a test reached the network")

    monkeypatch.setattr(rest.httpx, "request", refuse)
