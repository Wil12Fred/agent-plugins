"""The whole policy of a conversation: what every message a channel receives becomes.

* a message in a channel an **alert route** claims is an item for the route's worker, a reply
  in an item's thread, or chatter; nothing there opens a session, the control channel included
  (a route with ``from`` is how the operator's own requests reach a worker). The exception is
  a reply in a thread we started: it goes to that thread's session;
* a **direct message** (a person's private conversation with us) is handled as one in the control
  channel, when somebody is named in ``allowed_users``;
* a **thread reply** in the control channel goes to the session that thread is about;
* a **top-level message** there opens a new session.

Guards, in the order they run, each one because of a real failure:

1. wrong channel -> ignore (a channel plugin may receive a whole workspace);
2. not a person (our own posts, API posts, edits, joins) -> ignore.
   **Config-independent on purpose**: it holds when the allowlist is
   empty, where the next guard is open. Without it the session manager ingests its own completion
   notice and every answer spawns a new session. The one exception is
   :func:`agent_sessions.access.is_tool_instruction`, in a thread we started;
3. not trusted -> ignore;
4. already seen -> ignore: services redeliver.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from logging import Logger, getLogger
from typing import TYPE_CHECKING

from agent_sessions import access, threads
from agent_sessions.alerts import ALERT, AlertEvent, classify
from agent_sessions.ports import PERSON, Channel, Message
from agent_sessions.routes import Route

if TYPE_CHECKING:
    from agent_sessions.core import Core

ID_LENGTH = 8
"""Shorter than this is a word, whatever sessions it happens to be the beginning of."""

Start = Callable[[Callable[[], object], str], None]


def in_thread(work: Callable[[], object], name: str) -> None:
    """Run ``work`` on a daemon thread, so the channel is never kept waiting."""
    threading.Thread(target=work, name=name, daemon=True).start()


@dataclass
class Dedup:
    """The last ``limit`` messages handled, so a redelivery is recognised."""

    limit: int = 2000
    _seen: OrderedDict[str, None] = field(default_factory=OrderedDict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def seen(self, key: str) -> bool:
        """True when ``key`` was already handled; otherwise records it (evicting the oldest)."""
        with self._lock:
            if key in self._seen:
                return True
            self._seen[key] = None
            if len(self._seen) > self.limit:
                self._seen.popitem(last=False)
            return False


def handle(message: Message, channel: Channel, core: Core) -> None:
    """Handle one message. See the module docstring for the order of the guards."""
    Conversation(channel, core.seen_by(channel.key)).handle(message)


@dataclass
class Conversation:
    """One channel's messages, over the core."""

    channel: Channel
    core: Core
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.conversation"))

    def handle(self, message: Message) -> None:
        route = self.core.routes.find(message.channel, self.channel.key)
        if route is not None:
            message = self._thread_known(message)
            if not (message.is_reply and message.thread_owned):
                self.receive_alert(message, route)
                return
        control = self.core.settings.control_channel(self.channel.key)
        if control and message.channel != control and not self._direct(message):
            return
        if message.email:
            # The text came out of a forwarded email's file: an item for a route, never an order.
            message = replace(message, text="", email=False)
        if message.kind != PERSON:
            # Asked in this order: finding out who started a thread may call the service.
            if not access.is_tool_instruction(message, self._allowed, self._find_token):
                return
            message = self._thread_known(message)
            if not (message.is_reply and message.thread_owned):
                return
        if not access.is_trusted(message, self._allowed):
            return
        if not message.id or self._seen(message):
            return
        if message.is_reply:
            self._reply(message)
        else:
            self._top_level(message)

    # --- the alerts path --------------------------------------------------------
    def receive_alert(self, message: Message, route: Route) -> AlertEvent | None:
        """Classify one message of a watched channel and, if it is an event, dispatch it.

        Returns the event whenever the message *is* one, redeliveries included. The dedup is
        consulted only then, so a message that is not an event keeps its own.
        """
        core = self.core
        event = classify(message, self.channel, route, core.store, core.limits)
        if event is None or self._seen(message):
            return event
        if event.kind == ALERT and event.known:
            core.delivery.logger.info(
                "item %s already in the ledger: not dispatched again (live)", event.key
            )
            return event
        core.start(lambda: core.delivery.dispatch(event, self.channel), "agent-sessions-alert")
        return event

    # --- the control channel ----------------------------------------------------
    def _reply(self, message: Message) -> None:
        where, thread = message.channel, message.thread
        self.logger.info("thread reply in %s thread=%s -> dispatching", where, thread)
        self.core.start(lambda: self._mark_working(where, thread), "agent-sessions-mark")
        self.core.start(lambda: self.dispatch_reply(message), "agent-sessions-reply")

    def _mark_working(self, where: str, thread: str) -> None:
        try:
            self.channel.mark_working(where, thread)
        except Exception as exc:  # noqa: BLE001 - cosmetic
            self.logger.error("mark working failed: %s", exc)

    def dispatch_reply(self, message: Message) -> None:
        """Send the reply that arrived, and only it, to the thread's session; answer there.

        Re-sending the whole thread each time repeated every earlier request.
        """
        sessions, channel = self.core.sessions, self.channel
        try:
            message = channel.context(message)
            instruction = self._instruction(message)
            if instruction is None:
                self._explain(message)
                return
            if instruction.text:
                note = sessions.texts("sent", sid=instruction.sid)
                channel.post(message.channel, note, thread=message.thread)
        except Exception as exc:  # noqa: BLE001 - nothing was sent; the log says why
            self.logger.error("thread read failed: %s", exc)
            return
        asked = f"{instruction.sid} {instruction.text}".strip()
        follower = self.core.follower
        before = follower.turn(instruction.sid)
        answer = sessions.dispatch(asked, audience=channel.label)
        posted = self._answer(message, instruction.sid, answer)
        if posted is None:
            return

        def show(text: str) -> None:
            body = self._body(message, instruction.sid, text)
            channel.edit(message.channel, posted, body, session=instruction.sid)

        def finish(text: str) -> None:
            if self._answer(message, instruction.sid, text) is None:
                show(text)  # the answer must not be lost with the message that announced it
            else:
                channel.delete(message.channel, posted)

        place = f"{channel.key}:{message.channel}:{message.thread}"
        follower.after(instruction.sid, before, answer, place, show, finish)

    def _body(self, message: Message, sid: str, text: str) -> str:
        who = self._mention(message)
        return self.core.sessions.texts("answer", short=sid[:8], mention=who, answer=text)

    def _answer(self, message: Message, sid: str, text: str) -> str | None:
        body = self._body(message, sid, text)
        try:
            return self.channel.post(message.channel, body, thread=message.thread, session=sid)
        except Exception as exc:  # noqa: BLE001 - the session did its work either way
            self.logger.error("thread answer post failed: %s", exc)
            return None

    def _explain(self, message: Message) -> None:
        """An id that fits several sessions is said to be so; nothing else is worth a post."""
        opening = message.text.split(maxsplit=1)
        if message.kind != PERSON or not opening or len(opening[0]) < ID_LENGTH:
            return
        why = self.core.sessions.lookup_error(opening[0])
        if why:
            self.channel.post(message.channel, why, thread=message.thread)

    def _instruction(self, message: Message) -> threads.Instruction | None:
        owned = bool(message.thread_owned)
        texts = access.instruction_texts([message], self._allowed, self._find_token, owned=owned)
        found = threads.resolve(
            texts,
            threads.hint(message, self._allowed),
            self._find_token,
            has_files=bool(message.attachments),
        )
        if found is None or not threads.wants_files(found, texts, message.attachments):
            return found
        files = self._fetched(message).attachments
        return threads.attach(found, files, self.core.settings.texts, self.channel.label)

    def _fetched(self, message: Message) -> Message:
        try:
            return self.channel.fetch(message)
        except Exception as exc:  # noqa: BLE001 - the session is told what is missing
            lost = tuple(replace(a, problem=str(exc)) for a in message.attachments)
            return replace(message, attachments=lost)

    def _mention(self, message: Message) -> str:
        """Who asked: with several people allowed, the answer is theirs. Nobody when mentions
        are off; the configured one for a post made with a tool."""
        user = self.core.settings.mention_user(self.channel.key)
        if user and message.kind == PERSON and message.author:
            user = message.author
        return f"{self.channel.mention(user)} " if user else ""

    def _top_level(self, message: Message) -> None:
        prompt = message.text.strip()
        if not prompt:
            return
        chosen = self.core.sessions.for_prompt(prompt)
        if chosen is None:
            self.logger.error("no agent engine is installed: message %s not handled", message.id)
            return
        engine, body = chosen
        self.logger.info("top-level message %s -> new %s session", message.id, engine.key)
        opener = self.core.opener
        self.core.start(
            lambda: opener.open(message, self.channel, engine, body), "agent-sessions-new"
        )

    # --- shared -----------------------------------------------------------------
    def _direct(self, message: Message) -> bool:
        """Anybody of the service can write to us directly, where the control channel takes only
        its members: an open list is not enough there, the person has to be named."""
        return message.direct and message.author in self._allowed

    @property
    def _allowed(self) -> frozenset[str]:
        return self.core.settings.allowed(self.channel.key)

    def _find_token(self, text: str) -> str | None:
        return self.core.sessions.find_token(text)

    def _seen(self, message: Message) -> bool:
        return self.core.dedup.seen(f"{self.channel.key}:{message.channel}:{message.id}")

    def _thread_known(self, message: Message) -> Message:
        """The message with ``thread_owned`` decided; unreadable counts as not ours."""
        if message.thread_owned is not None or not message.is_reply:
            return message
        try:
            return self.channel.context(message, owner_only=True)
        except Exception as exc:  # noqa: BLE001 - the safe answer is "somebody else's"
            self.logger.error("thread owner unknown: %s", exc)
            return replace(message, thread_owned=False)
