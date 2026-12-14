"""One dispatch policy shared by the CLI, every channel's own surface and the conversation.

* ``<sid> <instruction>`` goes to the engine that knows the id;
* a **bare id** returns that session's last response and runs nothing;
* ``<sid> stop|close|compact|clear`` are control words, not instructions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import ValidationError

from agent_sessions.ports import Engine
from agent_sessions.settings import Settings
from agent_sessions.texts import Texts

NOBODY: Callable[[str], str | None] = lambda sid: None  # noqa: E731


def matches(row: dict[str, Any], query: str) -> bool:
    """Case-insensitive AND-match of a free-text query against title/id/project."""
    haystack = " ".join(str(row.get(k, "")) for k in ("title", "short", "sid", "project")).lower()
    return all(term in haystack for term in query.lower().split())


@dataclass
class Sessions:
    """The sessions of every installed engine, behind one address: the session id."""

    engines: Callable[[], tuple[Engine, ...]]
    settings: Settings
    worker_of: Callable[[str], str | None] = NOBODY
    """The worker whose own session an id is: its next launch resumes it."""
    audience: Callable[[], str] = str
    """Who reads the answers when the caller does not say (the channel's label)."""

    @property
    def texts(self) -> Texts:
        return self.settings.texts

    # --- who knows what ---------------------------------------------------------
    def owner(self, sid: str) -> tuple[Engine, str] | None:
        """The engine that knows ``sid``, and the full id."""
        for engine in self.engines():
            full = engine.resolve(sid)
            if full:
                return engine, full
        return None

    def find_token(self, text: str) -> str | None:
        """The first token of ``text`` that some engine recognises as a session id."""
        return next((t for e in self.engines() if (t := e.find_token(text))), None)

    def default_engine(self) -> Engine | None:
        return next((e for e in self.engines() if not e.wake_word), None)

    def for_prompt(self, prompt: str) -> tuple[Engine, str] | None:
        """The engine a new conversation is for, and the prompt without its wake word.

        ``<wake word> <text>`` selects that engine; the bare word is a question about it, not
        an instruction for it, and goes to the default engine like any other text.
        """
        head, _, rest = prompt.strip().partition(" ")
        word, body = head.lower().rstrip(":,"), rest.strip()
        for engine in self.engines():
            if engine.wake_word and engine.wake_word == word and body:
                return engine, body
        default = self.default_engine()
        return (default, prompt.strip()) if default else None

    def lookup_error(self, sid: str) -> str:
        """Why ``sid`` names no session, when an engine can tell; ``""`` when it is unknown."""
        for engine in self.engines():
            explain = getattr(engine, "lookup_error", None)
            why = explain(sid) if explain else ""
            if why:
                return self.texts.say(why, engine)
        return ""

    def status_label(self, row: dict[str, Any]) -> str:
        """What a listing says of a row."""
        engine = self.engine(str(row.get("engine")))
        label = getattr(engine, "status_label", None)
        return str(label(row) if label else row.get("status") or "")

    def engine(self, key: str) -> Engine | None:
        return next((e for e in self.engines() if e.key == key), None)

    # --- reading ----------------------------------------------------------------
    def list_all(
        self,
        *,
        project: Path | None = None,
        all_projects: bool = True,
        live_only: bool = False,
        active_only: bool = False,
        engine: str = "all",
        limit: int = 10,
        query: str = "",
    ) -> list[dict[str, Any]]:
        """Merged session rows of every engine.

        ``live_only`` keeps the sessions confirmed open in a terminal. ``active_only`` also
        keeps the ones an engine reports busy and the named ones, which can be addressed
        while they wait. The unrestricted view includes closed transcripts.
        """
        rows: list[dict[str, Any]] = []
        for plugin in self.engines():
            if engine in ("all", plugin.key):
                rows += plugin.rows(
                    project=project,
                    all_projects=all_projects,
                    limit=limit,
                    include_closed=not (live_only or active_only),
                )
        if live_only:
            rows = [r for r in rows if r.get("pid")]
        elif active_only:
            rows = [r for r in rows if r.get("pid") or r.get("status") == "busy" or r.get("name")]
        return [r for r in rows if matches(r, query)] if query else rows

    def is_live(self, sid: str) -> bool:
        """True when the session has a live process (open in a terminal)."""
        found = self.owner(sid)
        return bool(found and found[0].live_pid(found[1]))

    def last_response(self, sid: str) -> str:
        """The session's current last answer, read-only and safe to poll. ``""`` if unknown."""
        found = self.owner(sid)
        return found[0].last_response(found[1]) if found else ""

    def health(self) -> dict[str, Any]:
        """Liveness of every installed engine: ``<key>_ok``, plus ``live`` open sessions."""
        return {
            **{f"{e.key}_ok": e.healthy() for e in self.engines()},
            "live": len(self.list_all(live_only=True, limit=100)),
        }

    # --- acting -----------------------------------------------------------------
    def _not_found(self, sid: str) -> str:
        return self.lookup_error(sid) or self.texts("not_found", sid=sid)

    def stop(self, sid: str) -> str:
        """Interrupt the current generation. Only a live session can be interrupted."""
        return self._on_process(sid, "not_live_stop", "stopped", "interrupt")

    def close(self, sid: str) -> str:
        """Terminate the session's process."""
        return self._on_process(sid, "not_live_close", "closed", "close")

    def _on_process(self, sid: str, dead: str, done: str, method: str) -> str:
        found = self.owner(sid)
        if not found:
            return self._not_found(sid)
        engine, full = found
        pid = engine.live_pid(full)
        if not pid:
            return self.texts(dead, short=full[:8])
        ok, info = getattr(engine, method)(pid)
        told = self.texts.say(info, engine)
        return self.texts(done, short=full[:8], info=told) if ok else told

    def history(self, sid: str) -> list[dict[str, Any]] | None:
        """What was said, oldest first; ``None`` when its engine cannot tell."""
        found = self.owner(sid)
        read = getattr(found[0], "history", None) if found else None
        return [dict(m) for m in read(found[1])] if found and read else None

    def open(self, sid: str, terminal: str = "") -> tuple[str | None, str]:
        """``(id, where)`` of the session opened in a terminal; ``(None, why)`` when not."""
        found = self.owner(sid)
        if not found:
            return None, self._not_found(sid)
        engine, full = found
        opener = getattr(engine, "open", None)
        if opener is None:
            return None, self.texts("cannot_open", engine=engine.label)
        opened, where = opener(full, terminal)
        return opened, self.texts.say(where, engine)

    def archive(self, sid: str) -> str:
        """Archive an inactive session without deleting its transcript."""
        found = self.owner(sid)
        if not found:
            return self._not_found(sid)
        engine, full = found
        worker = self.worker_of(full)
        if worker:
            return self.texts("archive_worker", short=full[:8], worker=worker)
        return self.texts.say(engine.archive(full), engine)

    def dispatch(
        self, text: str, *, wait: int | None = None, fork: bool = False, audience: str = ""
    ) -> str:
        """Route ``"<sid> [instruction]"`` to its engine and return the answer as text."""
        parts = text.split(None, 1)
        if not parts:
            return self.texts("usage")
        sid, instruction = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        word = instruction.casefold()
        if word in self.settings["stop_words"]:
            return self.stop(sid)
        if word in self.settings["close_words"]:
            return self.close(sid)
        if word in self.settings["compact_words"]:
            instruction = self.settings["compact_command"]
        elif word in self.settings["clear_words"]:
            instruction = self.settings["clear_command"]
        found = self.owner(sid)
        if not found:
            return self._not_found(sid)
        engine, full = found
        answer = engine.dispatch(
            full,
            instruction,
            wait=self.settings["wait"] if wait is None else wait,
            fork=fork,
            suffix=self.suffix(audience),
        )
        return self.texts.say(answer, engine)

    def start(
        self,
        engine: Engine,
        prompt: str,
        *,
        model: str = "",
        terminal: str = "",
        cwd: Path | None = None,
        audience: str = "",
    ) -> tuple[str | None, str, str | None]:
        """Open a new session; ``(id, where, answer)``, ``answer`` ``None`` if it comes later."""
        sid, where, answer = engine.start(
            prompt,
            cwd or self.settings.new_session_cwd,
            model=model or self.settings["new_session_model"],
            terminal=terminal or self.settings["new_session_terminal"],
            suffix=self.suffix(audience),
        )
        told = None if answer is None else self.texts.say(answer, engine)
        return sid, self.texts.say(where, engine), told

    def start_headless(
        self, engine: Engine, prompt: str, *, model: str = "", cwd: Path | None = None
    ) -> tuple[str | None, str]:
        """One answer with no terminal; ``(id, answer)``. Only an engine that offers it can."""
        if not getattr(engine, "headless", False):
            raise ValidationError(f"engine {engine.key!r} cannot answer without a terminal")
        sid, where, answer = self.start(engine, prompt, model=model, terminal="headless", cwd=cwd)
        return sid, answer or where

    def suffix(self, audience: str = "") -> str:
        return self.settings.reply_directive(audience or self.audience())
