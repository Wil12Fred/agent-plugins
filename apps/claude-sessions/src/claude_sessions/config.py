"""What ``claude-sessions`` can be configured with (see :mod:`opscore.config`).

Values are resolved when they are used, never at import: a ``.env`` loaded by the caller, or
a variable set afterwards, counts; and a bad value is an error of the command that needed it
instead of an import that fails.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from opscore import config as opsconfig
from opscore.config import Config, Product, Setting

from claude_sessions import legacy

NAME = "claude-sessions"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


def _whole(value: Any) -> int:
    found = opsconfig.integer(value)
    if found <= 0:
        raise ValueError("expected a whole number of seconds above 0")
    return found


def _state_home() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    # The XDG spec says a relative value is invalid and must be ignored.
    return Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"


def _setting(
    key: str, parse: Callable[[Any], Any], default: Any, help_: str, *, secret: bool = False
) -> Setting:
    env = f"CLAUDE_SESSIONS_{key.upper()}"
    return Setting(key, parse, default, help_, env, legacy.ALIASES.get(key, ()), secret)


def product() -> Product:
    """Built per call: the defaults under the home directory follow ``$HOME``."""
    home, state = Path.home() / ".claude", _state_home() / NAME
    text, path = opsconfig.text, opsconfig.path
    return Product(
        NAME,
        (
            _setting("claude_binary", text, "claude", "The Claude Code executable."),
            _setting("claude_home", path, home, "Where Claude Code keeps its state."),
            _setting("agents_timeout", _whole, 30, "Seconds for `claude agents`."),
            _setting("resume_timeout", _whole, 900, "Seconds a resumed turn may take."),
            _setting("answer_wait", _whole, 180, "Seconds to wait for a live answer."),
            _setting(
                "archived_sessions",
                path,
                state / "archived_sessions.json",
                "The list of archived session ids.",
            ),
            _setting("archive_dir", path, home / "archived-sessions", "Compressed transcripts."),
            _setting("permission_mode", text, "auto", "Mode of a new terminal session."),
            _setting("model", text, "", "Model of a new session; empty = Claude's own default."),
            _setting(
                "terminal", text, "auto", "Where a new session opens: auto|tmux|vscode|konsole."
            ),
            _setting("backend", text, "claude-code", "Worker backend: claude-code | ollama."),
            _setting("worker_model", text, "", "Worker model; required by the ollama backend."),
            _setting("ollama_url", text, DEFAULT_OLLAMA_URL, "Ollama address."),
            _setting("ollama_token", text, "ollama", "Token sent to Ollama.", secret=True),
            _setting("ollama_context", text, "", "Context length when Ollama does not say."),
            _setting("launch_timeout", _whole, 60, "Seconds for `claude --bg` to return."),
            _setting(
                "discovery_wait", opsconfig.seconds, 5.0, "Seconds to wait for a launch's real id."
            ),
        ),
    )


def _read() -> Config:
    return product().load()


SOURCE = opsconfig.Provider("claude_settings", _read)
current = SOURCE.current
use = SOURCE.use


def load(
    environ: Mapping[str, str] | None = None, options: Mapping[str, Any] | None = None
) -> Config:
    return product().load(environ=environ, options=options)


def get(key: str, environ: Mapping[str, str] | None = None) -> Any:
    return (current() if environ is None else load(environ))[key]




def example() -> str:
    return product().example()
