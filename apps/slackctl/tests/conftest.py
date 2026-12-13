"""No test reads this machine's Slack tokens, keyring or configuration."""

from __future__ import annotations

from pathlib import Path

import pytest

from slackctl import config


@pytest.fixture(autouse=True)
def nobodys_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (*config.VARIABLES.values(), config.APP_ENV, config.CONFIG_ENV):
        monkeypatch.delenv(name, raising=False)
    for name in ("SLACK_KEYRING_SERVICE", "SLACK_KEYRING_ACCOUNT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(config, "from_keyring", lambda service, account: None)
