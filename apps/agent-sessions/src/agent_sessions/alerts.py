"""What a message in a watched channel is: an alert, a reply in an item's thread, or nothing.

The control channel turns *every* human message into a session. A watched channel is the
opposite: a busy team channel where almost nothing is for us. So this path is deliberately
narrow, and it never writes to that channel. Two events exist, and everything else is ignored:

``ALERT``
    a top-level message whose text, accent-insensitive and upper-cased, contains the route's
    trigger for that channel. A trigger of ``*`` makes every top-level human message an alert
    (a Q&A channel), except those from the route's ``ignore_users``.
``THREAD_REPLY``
    a reply inside the thread of a remembered alert, or of any item the ledger holds with a
    status that is not terminal, from anyone not in the route's ``ignore_users``.

Unlike the control channel, a post made through the API is not a reason to drop a top-level
message here: a person using a tool is still that person. Our own posts, and posts with no
author, always are; that is what stops a loop.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from agent_sessions import items
from agent_sessions.ports import SELF, SYSTEM, TOOL, Channel, Message
from agent_sessions.queue import AlertStore
from agent_sessions.routes import ANY, Route

ALERT, THREAD_REPLY = "ALERT", "THREAD_REPLY"
KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
"""An issue-tracker key (``ABC-123``)."""
FIELD_RE = re.compile(r"^[\s*_~>•-]*([A-Za-zÀ-ÿ][\wÀ-ÿ .()/-]{0,40}?)[\s*_~]*:[\s*_~]*(.+?)\s*$")
"""``Label: value`` on one line, tolerating ``*bold*``/``_italic_`` around the label."""


@dataclass(frozen=True)
class Limits:
    """How much of a message is carried, and which slash commands are not messages."""

    reply: int = 400
    question: int = 1500
    commands: frozenset[str] = frozenset()


@dataclass(frozen=True)
class AlertEvent:
    """One thing for a route's worker to look at."""

    kind: str
    source: str
    """The channel plugin it came through."""
    channel: str
    id: str
    thread: str
    ticket: str | None
    author: str
    route: Route = field(repr=False)
    fields: dict[str, str] = field(default_factory=dict)
    text: str = ""
    question: bool = False
    """Came from a ``*`` channel: ``text`` is the whole question, not a reply."""
    known: bool = False
    """A top-level item already in the ledger: recognised, and never dispatched live again."""
    handler: str | None = None
    """For a reply: the sub-agent the ledger says is handling the item, if any."""
    test: bool = False
    request: bool = False
    """From a route with ``from``: the operator asking for something, not a report."""

    @property
    def key(self) -> str:
        """The ledger key of the item this event belongs to (its thread's first message)."""
        return items.make_key(self.channel, self.thread)


# --- detection --------------------------------------------------------------
def plain(text: str | None) -> str:
    """Accent-insensitive, upper-cased text: ``Crítico`` and ``CRITICO`` compare equal."""
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().upper()


def is_alert(text: str | None, trigger: str) -> bool:
    """True when ``text`` contains ``trigger``, ignoring accents, case and runs of spaces."""
    want = " ".join(plain(trigger).split())
    return bool(want) and want in " ".join(plain(text).split())


def is_command(text: str, commands: frozenset[str]) -> bool:
    """True for a top-level slash command that a channel already handles itself."""
    match = re.match(r"^\s*/([A-Za-z][\w-]*)\b", text or "")
    return bool(match and match.group(1).casefold() in commands)


def parse_fields(text: str | None) -> dict[str, str]:
    """Every ``Label: value`` line of an alert, in order, labels kept as written.

    Generic on purpose: the alert template belongs to whoever posts it. A line whose "label"
    is a URL scheme (``https://…``) is not a field.
    """
    fields: dict[str, str] = {}
    for line in (text or "").splitlines():
        match = FIELD_RE.match(line)
        if not match:
            continue
        label, value = match.group(1).strip(), match.group(2).strip()
        if label.lower() in {"http", "https", "mailto"} or not value:
            continue
        fields.setdefault(label, value)
    return fields


def ticket_key(text: str | None) -> str | None:
    """The first issue-tracker key in ``text``, or ``None``."""
    match = KEY_RE.search(text or "")
    return match.group(1) if match else None


def _line(text: str, cap: int) -> str:
    return " ".join(text.split())[:cap]


# --- classification ---------------------------------------------------------
def classify(
    message: Message,
    channel: Channel,
    route: Route | None,
    store: AlertStore,
    limits: Limits,
) -> AlertEvent | None:
    """The event ``message`` is, or ``None``.

    Pure apart from :meth:`agent_sessions.queue.AlertStore.admit`, which records a top-level item in
    the ledger and says whether it was already there (``known``).
    """
    if route is None or message.kind in (SELF, SYSTEM):
        return None
    if not message.id or not message.author:
        return None  # no person posts without an author
    if not message.is_reply and is_command(message.text, limits.commands):
        return None
    if message.kind == TOOL and route.from_users:
        # Under `from`, the author's own words are what is routed. A post made through the
        # API under their name is the worker writing, and routing it back would loop.
        return None
    common: dict[str, Any] = {
        "source": channel.key,
        "channel": message.channel,
        "id": message.id,
        "author": message.author,
        "route": route,
        "test": route.is_test(message.channel),
        "request": bool(route.from_users),
    }
    if message.is_reply:
        return _reply(message, route, store, limits, common)
    return _top_level(message, channel, route, store, limits, common)


def _reply(
    message: Message, route: Route, store: AlertStore, limits: Limits, common: dict[str, Any]
) -> AlertEvent | None:
    # In any route, a reply made through the API is the worker writing under a person's name
    # (it replies as its operator): routing it back would hand the worker its own answer.
    if message.author in route.ignore_users or message.kind == TOOL:
        return None
    # A union of two sources: a thread the tracked alerts follow, or an item the ledger holds
    # open. Either one is enough; the reply is one event either way.
    alert = store.get(message.thread, route.follow_seconds)
    entry = store.ledger.get(items.make_key(message.channel, message.thread))
    if alert is None and not store.ledger.is_open(entry):
        return None
    return AlertEvent(
        kind=THREAD_REPLY,
        thread=message.thread,
        ticket=(alert or {}).get("ticket") or (entry or {}).get("ticket"),
        text=_line(message.text, limits.reply),
        question=bool(entry and entry.get("kind") == "question"),
        handler=(entry or {}).get("handler") or None,
        **common,
    )


def _top_level(
    message: Message,
    channel: Channel,
    route: Route,
    store: AlertStore,
    limits: Limits,
    common: dict[str, Any],
) -> AlertEvent | None:
    text, request = message.text, bool(route.from_users)
    if request and message.author not in route.from_users:
        return None  # under `from`, only those authors open items
    trigger = route.trigger_for(message.channel)
    question = trigger == ANY
    if question:
        # A Q&A channel: any human question, but never the operator's own posts.
        if not text.strip() or message.author in route.ignore_users:
            return None
    elif not is_alert(text, trigger):
        return None
    fields = {} if question else parse_fields(text)
    ticket = ticket_key(fields.get("Ticket") or text)
    fresh = store.admit(
        message,
        kind="question" if question else "alert",
        ticket=ticket,
        permalink=channel.link(message.channel, message.id),
        follow=route.follow_seconds,
    )
    # An alert's own text travels as its labelled fields; a forwarded email has none, so its
    # subject is the only thing the worker would otherwise lack.
    carried = question or request or message.email
    return AlertEvent(
        kind=ALERT,
        thread=message.id,
        ticket=ticket,
        fields=fields,
        text=_line(text, limits.question) if carried else "",
        question=question,
        known=not fresh,
        **common,
    )
