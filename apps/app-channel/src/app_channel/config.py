"""What ``app-channel`` is configured with: option -> environment -> file, no named defaults.

File: ``$XDG_CONFIG_HOME/app-channel/config.toml`` (or ``APP_CHANNEL_CONFIG``). The keyed
profiles themselves are the session manager's (its routes file); this file says only how they
are served. There is no default port and no default key: each refuses, naming what sets it.
The server listens on loopback only: the key protects it from other users of this machine,
nothing protects it from a network.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opscore import config as opsconfig
from opscore.config import Config, Product, Setting
from opscore.errors import ConfigError

NAME = "app-channel"


def port(value: Any) -> int:
    try:
        found = value if isinstance(value, int) else int(opsconfig.text(value))
    except ValueError:
        raise ValueError("expected a port number") from None
    if isinstance(found, bool) or not 1 <= found <= 65535:
        raise ValueError("expected a port between 1 and 65535")
    return found


def variable(value: Any) -> str:
    found = opsconfig.text(value).strip()
    if not found or not found.replace("_", "").isalnum() or found[0].isdigit():
        raise ValueError("expected an environment variable name")
    return found


def _state_home() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    return Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"


def product() -> Product:
    """Built per call: the default state directory follows ``$XDG_STATE_HOME``."""

    def setting(key: str, parse: Any, default: Any, help_: str) -> Setting:
        return Setting(key, parse, default, help_, f"APP_CHANNEL_{key.upper()}")

    return Product(
        NAME,
        (
            setting("port", port, None, "Port to listen on; required, there is no default."),
            setting("host", opsconfig.text, "127.0.0.1", "Loopback address to listen on."),
            setting(
                "key_env",
                variable,
                "APP_CHANNEL_KEY",
                "The variable holding the bearer key; the server refuses to start without it.",
            ),
            setting(
                "state_dir",
                opsconfig.path,
                _state_home() / NAME,
                "Where each key's session state and conversation are kept.",
            ),
            setting(
                "profiles",
                opsconfig.words,
                (),
                "The keyed profiles served; empty = every keyed profile of the routes file.",
            ),
            setting(
                "sweep_seconds",
                opsconfig.period,
                15.0,
                "How often the dormancy timers run (every request runs them too).",
            ),
            setting(
                "ping_seconds",
                opsconfig.period,
                10.0,
                "Seconds of silence before a stream says `ping`.",
            ),
        ),
    )


def load(
    options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    env = os.environ if environ is None else environ
    return product().load(options=options, environ=env)


def require_port(found: Config) -> int:
    value = found["port"]
    if value is None:
        raise ConfigError(
            "no port: set --port, APP_CHANNEL_PORT or `port` in the config file",
            detail="there is no default port",
        )
    return int(value)


def require_key(found: Config, environ: Mapping[str, str] | None = None) -> str:
    """The bearer key, from the variable ``key_env`` names. Refuses when it is unset."""
    name = found["key_env"]
    env = os.environ if environ is None else environ
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"no channel key: set {name}",
            detail="every request must carry it as a bearer token; the server does not start "
            "without one",
        )
    return value


def require_loopback(found: Config) -> str:
    host = str(found["host"]).strip()
    if host == "localhost":
        return "127.0.0.1"
    try:
        if ipaddress.ip_address(host).is_loopback:
            return host
    except ValueError:
        pass
    raise ConfigError(
        f"{host} is not a loopback address",
        detail="the channel serves this machine only; put a proxy you control in front of it "
        "to reach it from elsewhere",
    )


def example() -> str:
    lines = [product().example(), ""]
    lines += [
        "# The keyed profiles are declared in the session manager's routes file:",
        "# [profile.<name>]",
        '# engine = "<an installed worker runtime>"',
        '# cwd = "/absolute/folder"',
        "# instances = 4                      # the most LIVE sessions at once",
        "# keyed = true",
        '# output_schema = "/absolute/<name>.schema.json"',
        '# archive_offline_after = "10m"      # required: no built-in value',
        '# archive_idle_after = "30m"         # required: no built-in value',
        "# ...and the engine's own keys.",
        "# Or several models instead of one engine (engine:model ids, discovered at run time):",
        '# allow = ["<engine>:*"]             # globs; `agent-sessions models` lists the ids',
        '# default = "<engine>:<model>"       # required with allow or [[models]]',
        "# [[profile.<name>.models]]          # optional: id, label, that engine's keys",
    ]
    return "\n".join(lines)
