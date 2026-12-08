"""Which token a call uses. Nothing here has a default, and nothing prints a token.

``--as user`` (the default) is the person: ``SLACK_TOKEN`` (``xoxp-…``), or the keyring entry
named by ``SLACK_KEYRING_SERVICE`` and ``SLACK_KEYRING_ACCOUNT``. ``--as bot`` is the app:
``SLACK_BOT_TOKEN`` (``xoxb-…``). Slack decides what each may do by the token's scopes, so the
choice is also a choice of who the message is from.
"""

from __future__ import annotations

import os

from opscore.errors import ConfigError, ValidationError
from opscore.secrets import resolve

IDENTITIES = ("user", "bot")


def token(identity: str = "user") -> str:
    if identity not in IDENTITIES:
        raise ValidationError(f"--as is user or bot, not {identity!r}")
    if identity == "bot":
        found = os.environ.get("SLACK_BOT_TOKEN", "").strip()
        if not found:
            raise ConfigError("no bot token: set SLACK_BOT_TOKEN", detail="the app's xoxb- token")
        return found
    service = os.environ.get("SLACK_KEYRING_SERVICE", "").strip()
    account = os.environ.get("SLACK_KEYRING_ACCOUNT", "").strip()
    keyring = (service, account) if service and account else None
    user = resolve(env_var="SLACK_TOKEN", keyring=keyring, required=False)
    if not user:
        raise ConfigError(
            "no user token: set SLACK_TOKEN",
            detail="or name a keyring entry with SLACK_KEYRING_SERVICE and SLACK_KEYRING_ACCOUNT",
        )
    return user
