"""The plugin: Slack behind the session manager's channel port (``agent_sessions.channels``)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from logging import getLogger
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from agent_sessions.ports import Message, Operated

from slackbridge import access, files, inbound
from slackbridge import config as config_mod
from slackbridge import running as running_mod
from slackbridge.api import SlackAPI
from slackbridge.apps import NOTIFY_CAP, App
from slackbridge.apps import find as find_app
from slackbridge.config import SlackConfig
from slackbridge.running import AppSpec

if TYPE_CHECKING:
    from agent_sessions.core import Core

WORKING = "Trabajando"
WORKING_TAG = f"🛠 {WORKING} · "
"""Prepended to a parent message while its thread is being worked on."""
PERMALINK = re.compile(r"/archives/([A-Z0-9]+)/p(\d{7,})")


class SlackChannel:
    """Slack. Holds no policy: the session manager decides what each message becomes."""

    key = access.SLACK
    label = "Slack"

    def __init__(
        self, settings: SlackConfig | None = None, spec: AppSpec | None = None, peers: int = 0
    ) -> None:
        """``spec``: the app of the apps file this is; without one, the only app there is.
        ``peers``: how many others run beside it."""
        self._settings = settings
        self.spec = spec
        self.peers = peers
        if spec is not None:
            self.key = spec.key
        self._core: Core | None = None
        self._api: SlackAPI | None = None
        self._app: tuple[App | None] | None = None
        self.logger = getLogger("slackbridge")

    # --- several apps -------------------------------------------------------------
    def several(self) -> tuple[SlackChannel, ...]:
        """Each app of the apps file, or this one when there is no file."""
        running = running_mod.load()
        if running is None:
            return (self,)
        others = len(running.apps) - 1
        return tuple(SlackChannel(spec=spec, peers=others) for spec in running.apps)

    @property
    def events(self) -> Mapping[str, str]:
        """Each kind of event it takes, and the destination it goes to."""
        return self.spec.events if self.spec else {running_mod.MESSAGE: running_mod.SESSIONS}

    @property
    def takes_messages(self) -> bool:
        """Whether its messages are the session manager's."""
        return self.events.get(running_mod.MESSAGE) == running_mod.SESSIONS

    @property
    def operated(self) -> Operated | None:
        """Who uses it and where, when the apps file says it; else the manager's settings do."""
        if self.spec is None:
            return None
        return Operated(self.spec.control_channel, self.spec.allowed_users, self.spec.mention_user)

    # --- wiring -----------------------------------------------------------------
    def bind(self, core: Core) -> None:
        """The core whose sessions the buttons and commands drive."""
        self._core = core

    @property
    def core(self) -> Core:
        if self._core is None:
            raise RuntimeError("the channel was not bound to a session manager core")
        return self._core

    @property
    def config(self) -> SlackConfig:
        """Read when first used, so an installed plugin costs nothing and reads no keyring."""
        if self._settings is None:
            self._settings = config_mod.for_app(self.spec) if self.spec else config_mod.load()
        return self._settings

    @property
    def api(self) -> SlackAPI:
        """Kept, and with it its connection: a running answer is edited every few seconds."""
        if self._api is None:
            self._api = SlackAPI.bot(self.config)
        return self._api

    @property
    def app(self) -> App | None:
        """The package that draws this app; ``None`` when it is configured to have no face."""
        if self._app is None:
            self._app = (find_app(self.config["surface"]),)
        return self._app[0]

    def rendered(self, session: str, text: str) -> tuple[str, list[dict[str, Any]] | None]:
        """A session's answer: its blocks and the text beside them. Without a face, text alone,
        which starts with the session's id as every message of ours does."""
        if self.app is None:
            return f"`{session[:8]}` {text}", None
        return text, self.app.answer(session, text)

    @property
    def workspace_url(self) -> str:
        """The routes file's, which is where the operator wrote it, else the setting."""
        routes = self._core.routes.workspace_url if self._core else ""
        return str(routes or self.config["workspace_url"]).rstrip("/")

    # --- writing ------------------------------------------------------------------
    def post(
        self, channel: str, text: str, *, thread: str = "", session: str = "", preview: str = ""
    ) -> str:
        """A session's answer goes out as blocks with its buttons; Slack shows ``text`` only in
        the notification then, so it carries the preview."""
        if session:
            whole, blocks = self.rendered(session, text)
            shown = (preview or text)[:NOTIFY_CAP] if blocks else whole
            return self.api.post(channel, shown, thread_ts=thread or None, blocks=blocks)
        shown = preview[:NOTIFY_CAP] if preview else text
        return self.api.post(channel, shown, thread_ts=thread or None)

    def edit(self, channel: str, message: str, text: str, *, session: str = "") -> None:
        whole, blocks = self.rendered(session, text) if session else (text, None)
        self.api.edit(channel, message, whole[:NOTIFY_CAP] if blocks else whole, blocks=blocks)

    def delete(self, channel: str, message: str) -> None:
        if not self.api.delete(channel, message):
            self.logger.error("could not delete %s in %s", message, channel)

    def mark_working(self, channel: str, thread: str) -> None:
        """Prefix our own parent message with 🛠, so the active thread is obvious."""
        found = self.api.replies(channel, thread, limit=1)
        parent = found[0] if found else {}
        ours = self.config.bot_user_id
        blocks = parent.get("blocks") or []
        if not blocks or (ours and parent.get("user") != ours):
            return  # only ever edit our own messages
        head = blocks[0]
        node = head.get("text") if head.get("type") in ("header", "section") else None
        if not node or not isinstance(node.get("text"), str) or WORKING in node["text"]:
            return
        node["text"] = WORKING_TAG + node["text"]
        self.api.edit(channel, thread, WORKING, blocks=blocks)

    # --- addresses ------------------------------------------------------------------
    def link(self, channel: str, message: str, thread: str = "") -> str:
        base = self.workspace_url
        if not base:
            return ""
        link = f"{base}/archives/{channel}/p{message.replace('.', '')}"
        if thread and thread != message:
            link += f"?thread_ts={thread}&cid={channel}"
        return link

    def parse_link(self, text: str) -> tuple[str, str] | None:
        """A permalink to a reply carries ``thread_ts``; the thread's first message wins."""
        found = PERMALINK.search(text)
        if not found:
            return None
        channel, digits = found.group(1), found.group(2)
        thread = parse_qs(urlsplit(text.strip().strip("<>")).query).get("thread_ts")
        return channel, thread[0] if thread else f"{digits[:-6]}.{digits[-6:]}"

    def hyperlink(self, url: str, text: str) -> str:
        return f"<{url}|{text}>"

    def mention(self, user: str) -> str:
        return f"<@{user}>"

    # --- reading --------------------------------------------------------------------
    def message(self, event: dict[str, Any], channel: str = "") -> Message:
        return inbound.message(event, self.config.bot_user_id, channel)

    def history(self, channel: str, since: float) -> list[Message]:
        found = self.api.iter_history(channel, oldest=f"{since:.6f}")
        return [self.message(m, channel) for m in found if m.get("ts")]

    def context(self, message: Message, *, owner_only: bool = False) -> Message:
        """Read the message's thread: who started it and, unless ``owner_only``, its first
        message and what we wrote in it."""
        limit = 1 if owner_only else self.config["thread_limit"]
        return self.with_thread(
            message, self.api.replies(message.channel, message.thread, limit=limit)
        )

    def with_thread(self, message: Message, messages: list[dict[str, Any]]) -> Message:
        """``message`` with what its thread's ``messages`` (the first one first) say about it."""
        ours = self.config.bot_user_id
        first = messages[0] if messages else {}
        return replace(
            message,
            thread_owned=bool(ours) and first.get("user") == ours,
            thread_hint=inbound.own_text(messages[1:], ours),
            parent=self.message(first, message.channel) if first else None,
        )

    def fetch(self, message: Message) -> Message:
        return files.fetched(message, self.config)

    # --- serving ----------------------------------------------------------------------
    def serve(self, handler: Callable[[Message], None]) -> None:
        """Connect Socket Mode and hand every message over. Does not return."""
        from slackbridge.bolt_app import serve

        serve(self, handler)


CHANNEL = SlackChannel()
