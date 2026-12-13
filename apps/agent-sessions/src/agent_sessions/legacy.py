"""Every old name that keeps working, in one place.

The session manager was the inside of one channel's bridge, so its variables, its state files
and its first way of declaring a route carry that bridge's names. They are listed here and nowhere
else: this is the only module the layer gate lets name a channel. Credentials are not here;
they belong to the channel's own package.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError

CONTROL_CHANNEL = ("SLACK_CHANNEL_ID",)
ALLOWED_USERS = ("SLACK_ALLOWED_USER_IDS", "SLACK_PRIVATE_USER_ID")
MENTION_USER = ("SLACK_PRIVATE_USER_ID",)
NEW_SESSION_CWD = ("NEW_SESSION_CWD", "CODEX_SESSIONS_NEW_SESSION_CWD")
NEW_SESSION_TERMINAL = ("NEW_SESSION_TERMINAL",)
WATCHDOG = ("SLACK_WATCHDOG_SECONDS",)
STATE_FILE = ("SLACK_ALERTS_STATE",)
LEDGER_FILE = ("SLACKBRIDGE_ITEMS_FILE",)
ROUTES_FILE = ("SLACKBRIDGE_ROUTES_FILE",)
COMMAND = ("SLACKBRIDGE_BIN",)
TERMINAL_STATUSES = ("SLACKBRIDGE_TERMINAL_STATUSES",)

PLUGIN = "slack"
"""The channel plugin whose ids the old variables hold: they mean nothing in another service."""
SCOPED = ("control_channels", "allowed_users", "mention_user")


def scoped(value: Any) -> Any:
    """A value of one of the old variables, as that plugin's own."""
    if isinstance(value, dict):
        return {k or PLUGIN: v for k, v in value.items()}
    if isinstance(value, tuple):
        return tuple(f"{PLUGIN}={v}" for v in value)
    return f"{PLUGIN}={value}" if value else value


DIRECTORY = "slackbridge"
"""The directory name under the XDG bases: the state files are read where they are."""

ENV_ROUTE_NAME = "env"
CHANNELS = "SLACK_ALERTS_CHANNEL_ID"
TRIGGER = "SLACK_ALERTS_TRIGGER"
CHANNEL_TRIGGERS = "SLACK_ALERTS_CHANNEL_TRIGGERS"
SESSION = "SLACK_ALERTS_SESSION_NAME"
SESSION_CWD = "SLACK_ALERTS_SESSION_CWD"
IGNORE_USERS = "SLACK_ALERTS_IGNORE_USER_IDS"
SEED_STATE = "SLACK_ALERTS_SEED_STATE"
INSTRUCTIONS = "SLACK_ALERTS_INSTRUCTIONS"
BACKFILL_HOURS = "SLACK_ALERTS_BACKFILL_HOURS"
TERMINAL = "SLACK_ALERTS_TERMINAL"

ROUTE_VARIABLES = (
    CHANNELS,
    TRIGGER,
    CHANNEL_TRIGGERS,
    SESSION,
    SESSION_CWD,
    IGNORE_USERS,
    SEED_STATE,
    INSTRUCTIONS,
    BACKFILL_HOURS,
    TERMINAL,
)
"""The single-route variables the routes file replaces."""


def config_base(env: Mapping[str, str]) -> Path:
    xdg = env.get("XDG_CONFIG_HOME", "").strip()
    # The XDG spec says a relative value is invalid and must be ignored.
    return Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"


def routes_path(env: Mapping[str, str]) -> Path:
    return config_base(env) / DIRECTORY / "routes.toml"


def projects_path(env: Mapping[str, str]) -> Path:
    return config_base(env) / "agent-sessions" / "projects.toml"


def ledger_path(env: Mapping[str, str]) -> Path:
    state = env.get("XDG_STATE_HOME", "").strip()
    base = Path(state).expanduser() if state else Path.home() / ".local" / "state"
    return base / DIRECTORY / "items.json"


def state_path(env: Mapping[str, str]) -> Path:
    """Not under ``XDG_STATE_HOME``: it never was, and moving it would lose the queue."""
    return Path.home() / ".local" / "state" / DIRECTORY / "alerts.json"


def _ids(raw: str) -> list[str]:
    return sorted({x for x in raw.replace(",", " ").split() if x})


def _channel_triggers(raw: str) -> dict[str, str]:
    """``C1=*;C2=PHRASE`` as ``{channel: trigger}``; a malformed entry is refused, not skipped."""
    out: dict[str, str] = {}
    for part in (p.strip() for p in raw.split(";")):
        if not part:
            continue
        channel, sep, trigger = (x.strip() for x in part.partition("="))
        if not sep or not channel or not trigger:
            raise ConfigError(
                f"{CHANNEL_TRIGGERS} entry {part!r} is not CHANNEL=TRIGGER",
                detail="use ';' between entries, e.g. C123=*;C456=TICKET CRITICO",
            )
        out[channel] = trigger
    return out


def _hours(env: Mapping[str, str]) -> float | None:
    raw = env.get(BACKFILL_HOURS, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{BACKFILL_HOURS} must be a number of hours, got {raw!r}") from None
    if value < 0:
        raise ConfigError(f"{BACKFILL_HOURS} must be >= 0 (0 turns it off), got {raw!r}")
    return value


def _require(env: Mapping[str, str], channels: list[str], per_channel: dict[str, str]) -> None:
    unknown = sorted(set(per_channel) - set(channels))
    if unknown:
        raise ConfigError(
            f"{CHANNEL_TRIGGERS} names {', '.join(unknown)}, which {CHANNELS} does not watch",
            detail="a trigger for an unwatched channel would never fire; add the channel to "
            f"{CHANNELS} or drop it from {CHANNEL_TRIGGERS}",
        )
    # The global phrase is only optional when no watched channel falls back to it.
    needed = [TRIGGER] if set(channels) - set(per_channel) else []
    for name in (*needed, SESSION):
        if not env.get(name, "").strip():
            raise ConfigError(
                f"{CHANNELS} is set but {name} is not: set {name} in .env",
                detail="alert routing needs both a trigger phrase and a target session name; "
                f"unset {CHANNELS} to turn the feature off",
            )


def route_table(
    env: Mapping[str, str], *, cwd: Path, default_instructions: str
) -> dict[str, Any] | None:
    """The one route the old variables describe, as a routes-file table; ``None`` when unset.

    A half-configured feature is refused: a channel without a trigger or a session would not
    fail, it would route nothing, which reads exactly like "no alerts arrived".
    """
    channels = _ids(env.get(CHANNELS, ""))
    if not channels:
        return None
    per_channel = _channel_triggers(env.get(CHANNEL_TRIGGERS, ""))
    _require(env, channels, per_channel)
    ignore = env.get(IGNORE_USERS) or env.get(MENTION_USER[0], "")
    where = env.get(SESSION_CWD, "").strip()
    table: dict[str, Any] = {
        "name": ENV_ROUTE_NAME,
        "via": PLUGIN,
        "channels": channels,
        "channel_triggers": per_channel,
        "session": env[SESSION].strip(),
        "cwd": str(Path(where).expanduser() if where else cwd),
        "ignore_users": _ids(ignore),
        "instructions": env.get(INSTRUCTIONS, "").strip() or default_instructions,
    }
    if trigger := env.get(TRIGGER, "").strip():
        table["trigger"] = trigger
    if (hours := _hours(env)) is not None:
        table["backfill_hours"] = hours
    for key, name in (("seed_state", SEED_STATE), ("terminal", TERMINAL)):
        if value := env.get(name, "").strip():
            table[key] = value
    return table


OLD_CONFIG_VARIABLE = "GATEWAY_CONFIG"
"""The configuration file's variable from before the package was renamed."""


def old_env(key: str) -> str:
    """A setting's variable from before the package was renamed."""
    return f"GATEWAY_{key.upper()}"


def refuse_old_config(
    environ: Mapping[str, str],
    new_file: Path | None,
    new_variable: str,
    known: frozenset[str],
) -> None:
    """Refuse a configuration only the old name points at, instead of ignoring it.

    The package was called ``gateway``: its file was ``$XDG_CONFIG_HOME/gateway/config.toml``,
    or the one ``GATEWAY_CONFIG`` named. Reading neither would run on defaults and look
    configured, so when no new file is in use, an old one stops the start and says what to
    move. ``gateway`` is a common name: a file there counts only when it holds one of
    ``known``, this package's own keys; another program's file is left alone.
    """
    if new_file is not None:
        return
    old = environ.get(OLD_CONFIG_VARIABLE, "").strip()
    if old and not environ.get(new_variable, "").strip():
        raise ConfigError(
            f"{OLD_CONFIG_VARIABLE} is set and {new_variable} is not",
            detail=f"move that file's settings to a file {new_variable} names, "
            f"or to the default location, and unset {OLD_CONFIG_VARIABLE}",
        )
    xdg = environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    found = base / "gateway" / "config.toml"
    if found.is_file() and _holds_any(found, known):
        raise ConfigError(
            f"config file {found}: the package was renamed, so it is no longer read",
            detail=f"move it to {base / 'agent-sessions' / 'config.toml'}",
        )


def _holds_any(file: Path, keys: frozenset[str]) -> bool:
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False  # not readable as ours: another program's, or nobody's
    return bool(keys & set(data))
