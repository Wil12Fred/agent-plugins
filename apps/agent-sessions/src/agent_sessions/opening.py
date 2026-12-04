"""Opening a new session for a top-level message, and posting its first answer."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from logging import Logger, getLogger

from agent_sessions.ports import Channel, Engine, Message
from agent_sessions.sessions import Sessions


@dataclass
class Opener:
    """Starts a session in a message's thread."""

    sessions: Sessions
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    logger: Logger = field(default_factory=lambda: getLogger("agent_sessions.opening"))

    def open(self, message: Message, channel: Channel, engine: Engine, prompt: str) -> None:
        """Start a session with ``engine`` and answer in the message's thread.

        An engine that answers at once hands the answer back; one that opens a live terminal
        does not, and its transcript is polled until the answer stops growing.
        """
        texts, where_to = self.sessions.texts, (message.channel, message.id)
        pending = self._post(channel, where_to, texts("new_pending", engine=engine.key))
        sid, where, answer = self.sessions.start(engine, prompt, audience=channel.label)
        if sid and pending:
            # The id in the thread is what makes a follow-up sent meanwhile reach this session.
            started = texts("new_started", short=sid[:8], where=where)
            self._try(channel.edit, message.channel, pending, started)
        if answer is None:
            answer = self.first_answer(sid) if sid else where
        preview = answer
        if sid:
            answer = texts(
                "new_answer",
                short=sid[:8],
                where=where,
                mention=channel.mention(message.author),
                answer=answer,
            )
        # A notification shows the answer, not the line that says where the session is.
        posted = self._post(channel, where_to, answer, session=sid or "", preview=preview)
        if posted is not None and pending:
            self._try(channel.delete, message.channel, pending)

    def first_answer(self, sid: str) -> str:
        """Poll a new session's transcript until its answer is stable or the wait runs out."""
        settings = self.sessions.settings
        answer, stable = "", 0
        deadline = self.monotonic() + settings["new_session_wait"]
        while self.monotonic() < deadline:
            self.sleep(settings["poll_seconds"])
            current = self.sessions.last_response(sid)
            if current and current != answer:
                answer, stable = current, 0
            elif current:
                stable += 1
                if stable >= settings["stable_polls"]:
                    break
        return answer or self.sessions.texts("new_no_answer")

    def _post(
        self,
        channel: Channel,
        where: tuple[str, str],
        text: str,
        session: str = "",
        preview: str = "",
    ) -> str | None:
        try:
            return channel.post(where[0], text, thread=where[1], session=session, preview=preview)
        except Exception as exc:  # noqa: BLE001 - the session runs on; the log says the rest
            self.logger.error("new-session post failed: %s", exc)
            return None

    def _try(self, call: Callable[..., None], *args: str) -> None:
        try:
            call(*args)
        except Exception as exc:  # noqa: BLE001 - a cosmetic step must not lose the answer
            self.logger.error("new-session note failed: %s", exc)
