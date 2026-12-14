"""Which app and which token a call uses. Nothing here prints a token, and none is guessed.

A Slack app has up to four tokens, and each decides who acts and what Slack allows:

* ``user`` (``xoxp-…``): the person; what they post is theirs;
* ``bot`` (``xoxb-…``): the app;
* ``app`` (``xapp-…``): the app-level token, which opens a Socket Mode connection;
* ``config`` (``xoxe.…``): the configuration token, which edits app manifests.

With one app, each is an environment variable (:data:`VARIABLES`). With several, the
configuration file names them and says **where** each token is, never the token::

    default = "support"                        # optional: the app when --app is not given

    [apps.support]
    bot = "env:SUPPORT_BOT_TOKEN"
    app = "keyring:support-slack/app"          # service/account

An app named by ``--app``, ``SLACKCTL_APP`` or ``default`` uses its own tokens only: one it lacks is
an error, because falling back to the variables would act as another app.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from opscore.errors import ConfigError, ValidationError
from opscore.secrets import from_env, from_keyring

VARIABLES: Mapping[str, str] = {
    "user": "SLACK_TOKEN",
    "bot": "SLACK_BOT_TOKEN",
    "app": "SLACK_APP_TOKEN",
    "config": "SLACK_CONFIG_TOKEN",
}
IDENTITIES = tuple(VARIABLES)
READERS = ("user", "bot")
"""Who may read conversations: the other two only manage the app."""
APP_ENV = "SLACKCTL_APP"
CONFIG_ENV = "SLACKCTL_CONFIG"
NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
PREFIXES = ("xoxp", "xoxb", "xapp", "xoxe")
NEEDS = (("apps.connections.", "app"), ("apps.manifest.", "config"))
"""Methods Slack answers to one kind of token only."""

EXAMPLE = """\
# Where each Slack app's tokens are. Never a token itself: "env:VARIABLE" or
# "keyring:service/account" (secret-tool). Every key is optional.
# default = "support"

[apps.support]
user = "keyring:support-slack/user"   # xoxp-…  acts as the person
bot = "env:SUPPORT_BOT_TOKEN"         # xoxb-…  acts as the app
app = "env:SUPPORT_APP_TOKEN"         # xapp-…  opens Socket Mode
config = "env:SUPPORT_CONFIG_TOKEN"   # xoxe.…  edits the app's manifest
"""


@dataclass(frozen=True)
class Apps:
    """The configuration file: the apps, and the one used when none is named."""

    path: Path
    apps: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    default: str = ""


def path() -> Path:
    if named := os.environ.get(CONFIG_ENV, "").strip():
        return Path(named).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(base) if base else Path.home() / ".config") / "slackctl" / "config.toml"


def load() -> Apps:
    """Read and validate the file; no file is no apps, unless somebody pointed at one."""
    file = path()
    if not file.is_file():
        if os.environ.get(CONFIG_ENV, "").strip():
            raise ConfigError(f"{file}: does not exist ({CONFIG_ENV} points at it)")
        return Apps(file)
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{file}: cannot be read: {exc}") from None
    if unknown := sorted(set(data) - {"default", "apps"}):
        raise ConfigError(f"{file}: unknown key {unknown[0]!r}", detail="expected: default, apps")
    tables = data.get("apps", {})
    if not isinstance(tables, dict):
        raise ConfigError(f"{file}: 'apps' must be tables, [apps.<name>]")
    found = {name: _app(file, name, raw) for name, raw in tables.items()}
    default = data.get("default", "")
    if default and default not in found:
        raise ConfigError(f"{file}: default is {default!r}, which is not one of its apps")
    return Apps(file, found, default)


def _app(file: Path, name: str, raw: object) -> dict[str, str]:
    where = f"{file}: app {name!r}"
    if not NAME.fullmatch(name):
        raise ConfigError(f"{where}: a name is lowercase letters, digits, '-' and '_'")
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: must be a table")
    if unknown := sorted(set(raw) - set(IDENTITIES)):
        raise ConfigError(
            f"{where}: unknown key {unknown[0]!r}", detail=f"expected: {', '.join(IDENTITIES)}"
        )
    return {identity: secret_source(source, where, identity) for identity, source in raw.items()}


def secret_source(source: object, where: str, key: str) -> str:
    """``source`` when it says where a secret is: ``env:VARIABLE`` or ``keyring:service/account``.

    Raises:
        ConfigError: it says nothing of the kind, or it is a token itself, which is not shown.
    """
    if isinstance(source, str) and source.startswith(PREFIXES):
        raise ConfigError(
            f"{where}: {key!r} holds a token; say where it is instead",
            detail='"env:VARIABLE" or "keyring:service/account"; and since it was written '
            "in a file, replace that token in Slack",
        )
    kind, _, rest = source.partition(":") if isinstance(source, str) else ("", "", "")
    service, _, account = rest.partition("/")
    if not (kind == "env" and rest) and not (kind == "keyring" and service and account):
        raise ConfigError(f'{where}: {key!r} must be "env:VARIABLE" or "keyring:service/account"')
    return str(source)


def secret(source: str) -> str:
    """What a :func:`secret_source` points at, or ``""`` when it is not there."""
    kind, _, rest = source.partition(":")
    if kind == "env":
        return (from_env(rest) or "").strip()
    if kind == "keyring":
        service, _, account = rest.partition("/")
        return from_keyring(service, account) or ""
    return ""


def chosen(app: str = "") -> str:
    """The app a call is for: the one named, else the environment's, else the file's default;
    ``""`` when there is none and the plain variables are used."""
    found = load()
    name = app or os.environ.get(APP_ENV, "").strip() or found.default
    if name and name not in found.apps:
        known = ", ".join(sorted(found.apps)) or "none"
        raise ConfigError(
            f"no Slack app {name!r} in {found.path}",
            detail=f"configured: {known}; `slackctl apps example` shows the file",
        )
    return name


def identity_for(method: str, asked: str = "") -> str:
    """Whose token ``method`` goes with: the one asked for, else the only one it accepts, else
    the person's."""
    if asked:
        if asked not in IDENTITIES:
            raise ValidationError(f"--as is one of {', '.join(IDENTITIES)}, not {asked!r}")
        return asked
    return next((kind for prefix, kind in NEEDS if method.startswith(prefix)), "user")


def find(identity: str, app: str = "") -> str:
    """The token, or ``""`` when it is not set. ``app`` as :func:`chosen` gives it."""
    if not app:
        if value := from_env(VARIABLES[identity]):
            return value.strip()
        service = os.environ.get("SLACK_KEYRING_SERVICE", "").strip()
        account = os.environ.get("SLACK_KEYRING_ACCOUNT", "").strip()
        if identity == "user" and service and account:
            return from_keyring(service, account) or ""
        return ""
    return secret(load().apps[app].get(identity, ""))


def token(identity: str = "user", app: str = "") -> str:
    """The token of ``identity`` for ``app``.

    Raises:
        ConfigError: it is not set; the message says what to set, never a value.
    """
    identity_for("", identity)
    name = chosen(app)
    if value := find(identity, name):
        return value
    if not name:
        hint = "or name apps in a file: `slackctl apps example`"
        if identity == "user":
            hint = f"or a keyring entry with SLACK_KEYRING_SERVICE and _ACCOUNT, {hint}"
        raise ConfigError(f"no {identity} token: set {VARIABLES[identity]}", detail=hint)
    found = load()
    if source := found.apps[name].get(identity):
        raise ConfigError(f"app {name!r}: its {identity} token, {source}, is empty or missing")
    raise ConfigError(
        f"app {name!r} has no {identity} token",
        detail=f'add {identity} = "env:VARIABLE" under [apps.{name}] in {found.path}',
    )


def status() -> list[dict[str, object]]:
    """Each app and which of its tokens are there. Never a value."""
    found = load()
    names = ["", *sorted(found.apps)]
    current = chosen()
    return [
        {
            "name": name or "(environment variables)",
            "used_by_default": name == current,
            "tokens": {
                identity: "set"
                if find(identity, name)
                else ("missing" if not name or identity in found.apps[name] else "not configured")
                for identity in IDENTITIES
            },
        }
        for name in names
    ]
