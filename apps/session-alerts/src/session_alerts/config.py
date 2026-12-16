"""What ``session-alerts`` can be configured with."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from notifiers import settings
from opscore import config
from opscore.config import Config, Product, Setting

from session_alerts.words import WORDS

PREFIX = "SESSION_ALERTS"


def _language(value: Any) -> str:
    found = config.text(value).strip().lower()
    if found not in WORDS:
        raise ValueError(f"expected one of {', '.join(WORDS)}")
    return found


def _s(key: str, parse: Any, default: Any, help: str) -> Setting:
    return Setting(key, parse, default, help, f"{PREFIX}_{key.upper()}")


PRODUCT = Product(
    "session-alerts",
    (
        _s(
            "command",
            config.text,
            "agent-sessions --json sessions list --live",
            "What lists the sessions, each with `needs`. Narrow it to what can say so: it runs "
            "at every look.",
        ),
        *settings(PREFIX),
        _s(
            "link",
            config.text,
            "",
            "What a tap opens: {name} (as in a web address), {need} and {sid} are filled in. "
            "Empty: nothing.",
        ),
        _s("language", _language, "en", f"The language of a push: {', '.join(WORDS)}."),
        _s("poll_seconds", config.period, 10.0, "Seconds between looks."),
        _s(
            "settle_seconds",
            config.seconds,
            20.0,
            "Seconds a session waits before it is told: whoever is at the keyboard answers first.",
        ),
    ),
)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)


def state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "session-alerts" / "told.json"
