"""The Slack calls the bridge makes, through ``slackctl``: the one client of this repository.

Identity rules (load-bearing, see :mod:`slackbridge.config`):

* the bridge posts as the **bot** (``SLACK_BOT_TOKEN``, ``xoxb-…``) so its own messages
  carry a ``bot_id`` and can be told from a person's instructions;
* the **user** token (``SLACK_TOKEN``, ``xoxp-…``) is only used where Slack requires the
  original author: ``chat.delete`` can only remove messages the calling identity wrote.

Nothing in this module prints or returns a token. What is repeated after a rate limit or a lost
connection is ``slackctl``'s rule: never a write that may have happened.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from opscore.errors import ApiError, AuthenticationError, ConfigError
from slackctl.client import Slack
from slackctl.methods import Method

from slackbridge.config import SlackConfig

_HISTORY_PAGE = 200
_REPLY_PAGE = 200


class SlackAPI:
    """Slack Web API calls the bridge needs, bound to one token identity."""

    def __init__(self, token: str, *, identity: str = "bot") -> None:
        """Args:
        token: an ``xoxb-``/``xoxp-`` token. Never logged.
        identity: ``"bot"`` or ``"user"``, used only in error messages.
        """
        self._slack = Slack(token)
        self.identity = identity

    @classmethod
    def bot(cls, config: SlackConfig) -> SlackAPI:
        """Client posting as the app. This is the correct identity for the bridge."""
        return cls(config.require_bot_token(), identity="bot")

    @classmethod
    def user(cls, config: SlackConfig) -> SlackAPI:
        """Client acting as the human, where the human must be the author."""
        return cls(config.require_user_token(), identity="user")

    # --- reads -------------------------------------------------------------
    def history(
        self, channel: str, *, limit: int = _HISTORY_PAGE, oldest: str = ""
    ) -> list[dict[str, Any]]:
        """Top-level messages of ``channel``, newest first (one page), after ``oldest`` if set."""
        return self.history_page(channel, limit=limit, oldest=oldest)[0]

    def history_page(
        self, channel: str, *, limit: int = _HISTORY_PAGE, oldest: str = ""
    ) -> tuple[list[dict[str, Any]], bool]:
        """One page of :meth:`history`, and whether Slack has more after it."""
        since = {"oldest": oldest} if oldest else {}
        resp = self.call("conversations.history", channel=channel, limit=limit, **since)
        more = bool(
            resp.get("has_more") or (resp.get("response_metadata") or {}).get("next_cursor")
        )
        return list(resp.get("messages", [])), more

    def iter_history(self, channel: str, **since: str) -> Iterator[dict[str, Any]]:
        """Every top-level message of ``channel`` (``oldest=`` a time), page by page."""
        cursor: str | None = None
        while True:
            resp = self.call(
                "conversations.history",
                channel=channel,
                limit=_HISTORY_PAGE,
                **since,
                **({"cursor": cursor} if cursor else {}),
            )
            yield from resp.get("messages", [])
            cursor = (resp.get("response_metadata") or {}).get("next_cursor") or None
            if not cursor:
                return

    def replies(self, channel: str, ts: str, *, limit: int = _REPLY_PAGE) -> list[dict[str, Any]]:
        """A thread's messages. Index 0 is the parent; the rest are the replies."""
        return self._messages("conversations.replies", channel=channel, ts=ts, limit=limit)

    def dm_channel(self, *, email: str = "", user_id: str = "") -> str:
        """Resolve a DM channel id from a user id, or from an email as a last resort.

        ``users.lookupByEmail`` needs ``users:read.email``; passing ``user_id`` skips that
        scope entirely.
        """
        uid = user_id
        if not uid:
            if not email:
                raise ConfigError("no Slack recipient: pass a user id or set SLACK_PRIVATE_EMAIL")
            uid = self.call("users.lookupByEmail", email=email)["user"]["id"]
        return str(self.call("conversations.open", users=uid)["channel"]["id"])

    # --- writes ------------------------------------------------------------
    def post(
        self,
        channel: str,
        text: str,
        *,
        thread_ts: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
    ) -> str:
        """Post a message; returns its ``ts``. ``thread_ts`` keeps it inside a thread."""
        kwargs: dict[str, Any] = {"channel": channel, "text": text}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        if blocks:
            kwargs["blocks"] = blocks
        return str(self.call("chat.postMessage", **kwargs)["ts"])

    def edit(
        self, channel: str, ts: str, text: str, *, blocks: list[dict[str, Any]] | None = None
    ) -> str:
        """Replace a message authored by this identity; returns its timestamp."""
        kwargs: dict[str, Any] = {"channel": channel, "ts": ts, "text": text}
        if blocks:
            kwargs["blocks"] = blocks
        return str(self.call("chat.update", **kwargs)["ts"])

    def auth_user_id(self) -> str:
        """Return the user id belonging to this token."""
        return str(self.call("auth.test").get("user_id") or "")

    def delete(self, channel: str, ts: str) -> bool:
        """Delete one message. ``True`` when it is gone (already-deleted counts as gone).

        Only the identity that authored a message may delete it, which is why the
        purge path tries the bot client and then the user client.
        """
        try:
            self.call("chat.delete", channel=channel, ts=ts)
        except (ApiError, AuthenticationError) as exc:
            return "message_not_found" in exc.message
        return True

    # --- plumbing ----------------------------------------------------------
    def _messages(self, method: str, **kwargs: Any) -> list[dict[str, Any]]:
        return list(self.call(method, **kwargs).get("messages", []))

    def call(self, method: str, **args: Any) -> dict[str, Any]:
        """Any method, by Slack's name; what it reads is told by the name."""
        return self._slack.call(method, args, reads=Method(method).reads)
