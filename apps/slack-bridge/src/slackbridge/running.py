"""Which Slack apps this bridge runs, who uses each one, and where its events go.

One file, ``$XDG_CONFIG_HOME/slack-bridge/apps.toml`` (or ``SLACK_BRIDGE_APPS_FILE``). Without it
there is one app, described by the variables of :mod:`slackbridge.config`, as always.

The tokens are not here: they are those of the ``slackctl`` app of the same name. Which worker a
message reaches is not here either: that is the session manager's routes file. This says who may
use an app, and which **destination** each kind of event goes to.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agent_sessions.ports import EVERYBODY
from opscore.errors import ConfigError
from slackctl.config import NAME, secret_source

FILE_ENV = "SLACK_BRIDGE_APPS_FILE"
SLACK = "slack"
SESSIONS, NOWHERE = "sessions", "none"
"""The two destinations there always are: the session manager, and none."""
MESSAGE = "message"
OURS = frozenset({"app_home_opened"})
"""Events the package that draws the app answers itself."""
EVENT = re.compile(r"[a-z][a-z0-9_]*")
PREFIX = re.compile(r"[a-z0-9][a-z0-9_-]{0,20}")
APP_KEYS = frozenset(
    {
        "control_channel",
        "bot_user_id",
        "allowed_users",
        "mention_user",
        "workspace_url",
        "surface",
        "command_prefix",
        "events",
    }
)

EXAMPLE = f"""\
# The Slack apps this bridge runs, each with its own connection.
# Its tokens (bot, app, user) are those of the slackctl app of the same name:
# `slackctl apps example`.

[apps.support]
control_channel = "C0123456789"     # where it takes instructions and says how it is
bot_user_id = "U0123456789"         # its own id: `slackctl auth.test --app support --as bot`
allowed_users = ["U0000000001"]     # who may use it; ["{EVERYBODY}"] is anyone who can write to it
# mention_user = "U0000000001"      # who is mentioned when an answer is ready
# surface = "slack-app"             # the package that draws it, or "{NOWHERE}" for messages only
# command_prefix = "support-"       # /support-sessions: a workspace has one command of each name

[apps.support.events]               # each kind of event, and where it goes
message = "{SESSIONS}"                # the session manager: its routes choose the worker
reaction_added = "crm"              # an address below, or an installed plugin

[destinations.crm]
url = "https://crm.example.com/slack"
secret = "env:CRM_SLACK_SECRET"     # what each delivery is signed with
"""


@dataclass(frozen=True)
class AppSpec:
    """One app of the file."""

    name: str
    control_channel: str
    bot_user_id: str
    allowed_users: frozenset[str]
    events: Mapping[str, str]
    mention_user: str = ""
    workspace_url: str = ""
    surface: str = ""
    command_prefix: str = ""

    @property
    def key(self) -> str:
        """Its channel in the session manager, what a route's ``via`` says. An app called
        ``slack`` keeps the key of the only app there was, and with it what was queued."""
        return SLACK if self.name == SLACK else f"{SLACK}:{self.name}"


@dataclass(frozen=True)
class Address:
    """An application that receives events over HTTP."""

    name: str
    url: str
    secret: str
    """Where the signing secret is, never the secret."""


@dataclass(frozen=True)
class Running:
    path: Path
    apps: tuple[AppSpec, ...]
    addresses: Mapping[str, Address] = field(default_factory=dict)


def path(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    if named := env.get(FILE_ENV, "").strip():
        return Path(named).expanduser()
    base = env.get("XDG_CONFIG_HOME", "").strip()
    root = Path(base) if base else Path.home() / ".config"
    return root / "slack-bridge" / "apps.toml"


def load(environ: Mapping[str, str] | None = None) -> Running | None:
    """The apps of the file; ``None`` without one. Reads no token."""
    env = os.environ if environ is None else environ
    file = path(env)
    if not file.is_file():
        if env.get(FILE_ENV, "").strip():
            raise ConfigError(f"{file}: does not exist ({FILE_ENV} points at it)")
        return None
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{file}: cannot be read: {exc}") from None
    _known(data, {"apps", "destinations"}, f"{file}")
    addresses = {
        name: _address(name, raw, f"{file}: destination {name!r}")
        for name, raw in _tables(data, "destinations", f"{file}").items()
    }
    apps = tuple(
        _app(name, raw, f"{file}: app {name!r}")
        for name, raw in _tables(data, "apps", f"{file}").items()
    )
    if not apps:
        raise ConfigError(f"{file}: names no app", detail="`slack-bridge apps example` shows one")
    return Running(file, apps, addresses)


def _known(raw: Mapping[str, Any], keys: set[str] | frozenset[str], where: str) -> None:
    if unknown := sorted(set(raw) - keys):
        raise ConfigError(
            f"{where}: unknown key {unknown[0]!r}", detail=f"expected: {', '.join(sorted(keys))}"
        )


def _tables(data: Mapping[str, Any], key: str, where: str) -> dict[str, Mapping[str, Any]]:
    found = data.get(key, {})
    if not isinstance(found, dict) or not all(isinstance(v, dict) for v in found.values()):
        raise ConfigError(f"{where}: {key!r} must be tables, [{key}.<name>]")
    for name in found:
        if not NAME.fullmatch(name):
            raise ConfigError(
                f"{where}: {key} {name!r}: a name is lowercase letters, digits, '-' and '_'"
            )
    return found


def _text(raw: Mapping[str, Any], key: str, where: str, why: str = "") -> str:
    """The text of ``key``; with ``why``, one that must be there."""
    value = raw.get(key, "")
    if not isinstance(value, str) or (why and not value.strip()):
        raise ConfigError(
            f"{where}: {key!r} is required: {why}" if why else f"{where}: {key!r} must be text"
        )
    return value.strip()


def _app(name: str, raw: Mapping[str, Any], where: str) -> AppSpec:
    _known(raw, APP_KEYS, where)
    users = raw.get("allowed_users", [])
    if not isinstance(users, list) or not all(isinstance(u, str) and u.strip() for u in users):
        raise ConfigError(f"{where}: 'allowed_users' must be a list of ids, or [\"{EVERYBODY}\"]")
    events = raw.get("events")
    if not isinstance(events, dict) or not events:
        raise ConfigError(
            f"{where}: no destination: nothing says where its events go",
            detail=f'add [apps.{name}.events] with message = "{SESSIONS}", an address of '
            f'[destinations], an installed one, or "{NOWHERE}"',
        )
    for kind, target in events.items():
        if not EVENT.fullmatch(kind) or not isinstance(target, str) or not target.strip():
            raise ConfigError(f"{where}: events: {kind!r} must name a destination")
        if kind in OURS:
            raise ConfigError(f"{where}: events: {kind!r} is answered by the app's own package")
        if target == SESSIONS and kind != MESSAGE:
            raise ConfigError(f"{where}: events: {kind!r}: the session manager takes messages only")
    prefix = _text(raw, "command_prefix", where)
    if prefix and not PREFIX.fullmatch(prefix):
        raise ConfigError(f"{where}: 'command_prefix' is lowercase letters, digits, '-' and '_'")
    return AppSpec(
        name=name,
        control_channel=_text(
            raw, "control_channel", where, "where it takes instructions and says how it is"
        ),
        bot_user_id=_text(
            raw,
            "bot_user_id",
            where,
            f"its own id, never obeyed: `slackctl auth.test --app {name} --as bot` says it",
        ),
        allowed_users=frozenset(u.strip() for u in users),
        events=dict(events),
        mention_user=_text(raw, "mention_user", where),
        workspace_url=_text(raw, "workspace_url", where),
        surface=_text(raw, "surface", where),
        command_prefix=prefix,
    )


def _address(name: str, raw: Mapping[str, Any], where: str) -> Address:
    _known(raw, {"url", "secret"}, where)
    if name in (SESSIONS, NOWHERE):
        raise ConfigError(f"{where}: {name!r} is a destination there always is")
    url = _text(raw, "url", where, "the address that receives the events")
    parts = urlsplit(url)
    here = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if not parts.hostname or parts.scheme not in (("http", "https") if here else ("https",)):
        raise ConfigError(f"{where}: 'url' must be https (http only on this machine)")
    if parts.username or parts.password:
        raise ConfigError(f"{where}: 'url' holds a password; the deliveries are signed instead")
    if "secret" not in raw:
        raise ConfigError(
            f"{where}: 'secret' is required: without it nobody can tell who sent an event",
            detail='"env:VARIABLE" or "keyring:service/account"',
        )
    return Address(name, url, secret_source(raw["secret"], where, "secret"))
