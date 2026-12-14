"""Slack's own configuration: credentials, and how this channel talks to Slack.

Where messages are taken, who may drive sessions, the routes and their state belong to the
session manager, which reads the old ``SLACK_*`` names of those as aliases.

Two token identities exist and they are not interchangeable:

``SLACK_BOT_TOKEN`` (``xoxb-…``)
    The app's own identity. **This is the one the bridge must post with.** Reply processing
    separates a person's instructions from our own posts by ``bot_id``/``app_id``; posting with
    the user token makes them indistinguishable, so the parser re-ingests its own output and
    loops.

``SLACK_TOKEN`` (``xoxp-…``)
    The operator's user identity. Only used where the *user* must be the author (deleting the
    human's own messages, fetching files, the MCP tools).

Tokens are never printed: ``config show`` and ``check`` redact them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from opscore.config import Config, Product, Setting, path, period, seconds, size, text
from opscore.env import load_env_file
from opscore.errors import ConfigError
from opscore.secrets import from_keyring
from slackctl import config as slack_tokens

from slackbridge.running import AppSpec

NAME = "slack-channel"
REQUIRED_BOT_SCOPES = ("users:read.email", "im:write", "chat:write", "im:history")
"""Minimum scopes for the bridge: resolve a DM by email, open it, post, read it back."""


def _cache(env: Mapping[str, str]) -> Path:
    xdg = env.get("XDG_CACHE_HOME", "").strip()
    # The XDG spec says a relative value is invalid and must be ignored.
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".cache"
    return base / "slackbridge/attachments"


def stripped(value: Any) -> str:
    return text(value).strip()


def product(env: Mapping[str, str] | None = None) -> Product:
    """Built per call: the defaults under the home directory follow the environment."""
    values = os.environ if env is None else env
    return Product(
        NAME,
        (
            Setting(
                "bot_token",
                stripped,
                "",
                "The app's token (xoxb-…): what it posts with.",
                "SLACK_BOT_TOKEN",
                secret=True,
            ),
            Setting(
                "app_token",
                stripped,
                "",
                "The app-level token (xapp-…) Socket Mode opens with.",
                "SLACK_APP_TOKEN",
                secret=True,
            ),
            Setting(
                "user_token",
                stripped,
                "",
                "The operator's token (xoxp-…); else the keyring's.",
                "SLACK_TOKEN",
                secret=True,
            ),
            Setting(
                "keyring_service",
                text,
                "slack-user-oauth",
                "Keyring service of that token.",
                "SLACK_KEYRING_SERVICE",
            ),
            Setting(
                "keyring_account",
                text,
                values.get("USER") or "default",
                "Keyring account of that token.",
                "SLACK_KEYRING_ACCOUNT",
            ),
            Setting(
                "bot_user_id",
                stripped,
                "",
                "The app's own user id: never an author to obey.",
                "SLACK_BOT_USER_ID",
            ),
            Setting(
                "surface",
                stripped,
                "",
                "The installed package that draws the app (buttons, commands, Home), or `none`; "
                "unset: the only one installed.",
                "SLACK_SURFACE",
            ),
            Setting(
                "workspace_url",
                stripped,
                "",
                "https://<workspace>.slack.com, for links.",
                "SLACK_WORKSPACE_URL",
            ),
            Setting(
                "private_email",
                stripped,
                "",
                "Who a direct message is opened with.",
                "SLACK_PRIVATE_EMAIL",
            ),
            Setting(
                "attachments_dir",
                path,
                _cache(values),
                "Where a thread's files are saved.",
                "SLACK_ATTACHMENTS_DIR",
            ),
            Setting(
                "attachment_bytes",
                size,
                25_000_000,
                "The largest file that is fetched.",
                "SLACK_ATTACHMENT_BYTES",
            ),
            Setting(
                "reply_check",
                stripped,
                None,
                "Command that must approve a slack_reply of kind answer: it gets the text "
                "(and its sources) on stdin and `--kind answer`, and passes when it exits 0 "
                "with a last JSON line whose `grounded` (or `data.grounded`) is true. "
                "`off` posts answers unchecked; unset refuses them.",
                "SLACK_REPLY_CHECK",
            ),
            Setting("thread_limit", size, 50, "Messages read from a thread.", "SLACK_THREAD_LIMIT"),
            Setting(
                "stream_seconds",
                period,
                3.0,
                "Seconds between updates of a running answer.",
                "SLACK_STREAM_SECONDS",
            ),
            Setting(
                "delete_pause",
                seconds,
                0.25,
                "Seconds between deletions: they are rate-limited.",
                "SLACK_DELETE_PAUSE",
            ),
        ),
    )


@dataclass(frozen=True)
class SlackConfig:
    """The resolved settings."""

    config: Config
    app: str = ""
    """The ``slackctl`` app whose tokens these are; ``""``: the variables of this package."""

    def __getitem__(self, key: str) -> Any:
        return self.config[key]

    @property
    def bot_user_id(self) -> str:
        return str(self["bot_user_id"])

    @cached_property
    def user_token(self) -> str:
        """The operator's token, from the environment or the keyring; ``""`` when neither."""
        if self.app:
            return slack_tokens.find("user", self.app)
        if self["user_token"]:
            return str(self["user_token"])
        return from_keyring(self["keyring_service"], self["keyring_account"]) or ""

    @property
    def bot_token(self) -> str:
        """The app's token, or ``""``; never an error."""
        return slack_tokens.find("bot", self.app) if self.app else str(self["bot_token"])

    @property
    def app_token(self) -> str:
        """The app-level token, or ``""``; never an error."""
        return slack_tokens.find("app", self.app) if self.app else str(self["app_token"])

    def require_bot_token(self) -> str:
        """Return the bot token or explain, without leaking anything, that it is missing."""
        if self.app:
            return slack_tokens.token("bot", self.app)
        if not self["bot_token"]:
            raise ConfigError(
                "missing secret (Slack bot identity): set SLACK_BOT_TOKEN in .env",
                detail="the bridge must post as the app (xoxb-…); a user token makes its own "
                "posts look like yours and breaks reply parsing",
            )
        return str(self["bot_token"])

    def require_app_token(self) -> str:
        """Return the Socket Mode app-level token (``xapp-…``)."""
        if self.app:
            return slack_tokens.token("app", self.app)
        if not self["app_token"]:
            raise ConfigError(
                "missing secret (Socket Mode): set SLACK_APP_TOKEN in .env",
                detail="Socket Mode needs an app-level token with connections:write",
            )
        return str(self["app_token"])

    def require_user_token(self) -> str:
        if self.app:
            return slack_tokens.token("user", self.app)
        if not self.user_token:
            raise ConfigError("missing secret (Slack user identity): set SLACK_TOKEN in .env")
        return self.user_token


def load(
    options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> SlackConfig:
    """Resolve the configuration from the options, the environment, the file and the ``.env``."""
    if environ is None:
        load_env_file()
    return SlackConfig(product(environ).load(options=options, environ=environ))


def for_app(spec: AppSpec, environ: Mapping[str, str] | None = None) -> SlackConfig:
    """The settings of one app of the apps file: what it says of itself, the tokens of the
    ``slackctl`` app of its name, and for the rest (where files go, the reply check) the same
    as ever. It never uses the tokens of the variables: they are another app's."""
    own = {"bot_user_id": spec.bot_user_id, "surface": spec.surface}
    if spec.workspace_url:
        own["workspace_url"] = spec.workspace_url
    blank = {"bot_token": "", "app_token": "", "user_token": ""}
    return SlackConfig(load({**own, **blank}, environ).config, app=spec.name)
