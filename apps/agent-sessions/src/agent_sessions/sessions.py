"""One dispatch policy shared by the CLI, every channel's own surface and the conversation.

* ``<sid> <instruction>`` goes to the engine that knows the id;
* a **bare id** returns that session's last response and runs nothing;
* ``<sid> stop|close|compact|clear`` are control words, not instructions.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, NotFoundError, ValidationError

from agent_sessions import heard, opened_by
from agent_sessions.ports import Engine
from agent_sessions.settings import Settings
from agent_sessions.texts import Texts

NOBODY: Callable[[str], str | None] = lambda sid: None  # noqa: E731


NO_APP: Callable[[dict[str, Any]], str] = lambda row: ""  # noqa: E731


def _first(row: dict[str, Any]) -> str:
    """The first words said in a session, as far as its engine says them."""
    return str(row.get("opening") or "")


def matches(row: dict[str, Any], query: str) -> bool:
    """Case-insensitive AND-match of a free-text query against title/id/project."""
    haystack = " ".join(str(row.get(k, "")) for k in ("title", "short", "sid", "project")).lower()
    return all(term in haystack for term in query.lower().split())


ROW_LIMIT = 1000
"""How far into an engine's listing a row is looked for, when the engine cannot give one alone:
as far as the app lists."""
CLOSE_WAIT = 10.0
"""Seconds a session that was told to close is given to be gone."""
MOST_NAME = 100
"""The longest name a session is given."""


@dataclass
class Sessions:
    """The sessions of every installed engine, behind one address: the session id."""

    engines: Callable[[], tuple[Engine, ...]]
    settings: Settings
    worker_of: Callable[[str], str | None] = NOBODY
    """The worker whose own session an id is: its next launch resumes it."""
    audience: Callable[[], str] = str
    """Who reads the answers when the caller does not say (the channel's label)."""
    apps: Callable[[], Callable[[dict[str, Any]], str]] = lambda: NO_APP
    """Finds the application of a row (:func:`agent_sessions.core.app_of`), asked per listing."""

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
        app: str = "",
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
        return self._of(rows, query, app)

    def row_of(self, engine: Engine, sid: str) -> dict[str, Any] | None:
        """The one row of ``sid`` as ``sessions list`` gives it; ``None`` when it would not
        have it (archived, deleted). From the engine's own ``row`` when it has one, which is
        cheaper; else from its whole listing."""
        one = getattr(engine, "row", None)
        found = (
            one(sid)
            if one
            else next(
                (
                    r
                    for r in engine.rows(
                        project=None, all_projects=True, limit=ROW_LIMIT, include_closed=True
                    )
                    if r.get("sid") == sid
                ),
                None,
            )
        )
        if not found:
            return None
        row = self._of([found], "", "")[0]
        return {**row, "doing": self.doing(row)}

    def _of(self, rows: list[dict[str, Any]], query: str, app: str) -> list[dict[str, Any]]:
        """``rows``, each with its ``app``, those ``query`` and ``app`` ask for. Routes that do
        not validate name no application; they must not stop a listing."""
        try:
            find = self.apps()
        except BridgeError:
            if app:
                raise
            find = NO_APP
        rows = [
            {
                **{k: v for k, v in r.items() if k != "opening"},
                "app": find(r),
                "parent": r.get("parent") or opened_by.opener(_first(r)),
                "opener": opened_by.opener(_first(r)),
            }
            for r in rows
        ]
        return [
            r for r in rows if (not app or r["app"] == app) and (not query or matches(r, query))
        ]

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
        """Interrupt the current generation, in words."""
        return self.halt(sid)[1]

    def halt(self, sid: str) -> tuple[bool, str]:
        """:meth:`stop`, and whether it was done."""
        found = self.owner(sid)
        if not found:
            return False, self._not_found(sid)
        engine, full = found
        if (stop := getattr(engine, "stop", None)) is not None:
            told = stop(full)
        else:
            pid = engine.live_pid(full)
            told = engine.interrupt(pid) if pid else None
        if told is None:
            return False, self.texts("not_live_stop", short=full[:8])
        info = self.texts.say(told[1], engine)
        return told[0], self.texts("stopped", short=full[:8], info=info) if told[0] else info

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
        """What was said, oldest first; ``None`` when its engine cannot tell. Another session's
        words have the role ``agent`` and who wrote them in ``from``."""
        found = self.owner(sid)
        read = getattr(found[0], "history", None) if found else None
        return [heard.told(dict(m)) for m in read(found[1])] if found and read else None

    def doing(self, row: dict[str, Any]) -> str:
        """The last step of a busy row in a few words; ``""`` when there is none to tell."""
        engine = self.engine(str(row.get("engine")))
        read = getattr(engine, "activity", None)
        if row.get("status") != "busy" or read is None:
            return ""
        steps = read(str(row["sid"]))["steps"]
        last = steps[-1] if steps else {}
        return str(last.get("text") or last.get("name") or "")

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

    def _closed_first(self, engine: Engine, full: str) -> str:
        """Close an open session and wait for it to be gone; why not, or ``""``."""
        pid = engine.live_pid(full)
        if not pid:
            return ""
        done, info = engine.close(pid)
        if not done:
            return self.texts.say(info, engine)
        end = time.monotonic() + CLOSE_WAIT
        while engine.live_pid(full):
            if time.monotonic() >= end:
                return self.texts("still_open", short=full[:8])
            time.sleep(0.3)
        return ""

    def archive(self, sid: str, *, close: bool = False) -> str:
        """Archive an inactive session without deleting its transcript; with ``close``, an open
        one is closed first."""
        found = self.owner(sid)
        if not found:
            return self._not_found(sid)
        engine, full = found
        worker = self.worker_of(full)
        if worker:
            return self.texts("archive_worker", short=full[:8], worker=worker)
        if close and (why := self._closed_first(engine, full)):
            return why
        return self.texts.say(engine.archive(full), engine)

    def rename(self, sid: str, name: str) -> tuple[bool, str]:
        """Name a session, in its engine's own program too. A worker is found by its name, so
        its session keeps it."""
        found = self.owner(sid)
        if not found:
            return False, self._not_found(sid)
        engine, full = found
        wanted = " ".join("".join(c if c.isprintable() else " " for c in name).split())
        if not wanted or len(wanted) > MOST_NAME:
            return False, self.texts("bad_name", most=MOST_NAME)
        worker = self.worker_of(full)
        if worker:
            return False, self.texts("rename_worker", short=full[:8], worker=worker)
        give = getattr(engine, "rename", None)
        if give is None:
            return False, self.texts("cannot_rename", engine=engine.label)
        done, words = give(full, wanted)
        return done, self.texts.say(words, engine)

    def archived(
        self, *, engine: str = "all", limit: int = 10, query: str = "", app: str = ""
    ) -> list[dict[str, Any]]:
        """The archived sessions of every engine that can list them."""
        rows: list[dict[str, Any]] = []
        for plugin in self.engines():
            listed = getattr(plugin, "archived", None)
            if listed and engine in ("all", plugin.key):
                rows += listed(limit)
        return self._of(rows, query, app)

    def _archived_owner(self, sid: str) -> tuple[Engine, str] | str | None:
        """The engine and whole id of the one archived session ``sid`` starts; ``None`` when
        none does; why not, in words, when several do."""
        wanted = sid.strip().lower()
        found = [
            (plugin, str(row["sid"]))
            for plugin in self.engines()
            if wanted and (listed := getattr(plugin, "archived", None))
            for row in listed(10_000)
            if str(row.get("sid", "")).lower().startswith(wanted)
        ]
        if len(found) > 1:
            return self.texts("ambiguous_archived", sid=sid, count=len(found))
        return found[0] if found else None

    def unarchive(self, sid: str) -> str:
        """Bring an archived session back to the listings."""
        found = self._archived_owner(sid)
        if found is None:
            return self.texts("not_archived", sid=sid)
        if isinstance(found, str):
            return found
        engine, full = found
        bring = getattr(engine, "unarchive", None)
        if bring is None:
            return self.texts("cannot_unarchive", engine=engine.label)
        return self.texts.say(bring(full), engine)

    def is_archived(self, sid: str) -> bool:
        return isinstance(self._archived_owner(sid), tuple)

    def delete(self, sid: str, *, close: bool = False) -> str:
        """Delete a closed or an archived session for good; a worker's own session is refused.
        With ``close``, an open one is closed first."""
        found = self.owner(sid) or self._archived_owner(sid)
        if found is None:
            return self._not_found(sid)
        if isinstance(found, str):
            return found
        engine, full = found
        worker = self.worker_of(full)
        if worker:
            return self.texts("delete_worker", short=full[:8], worker=worker)
        remove = getattr(engine, "delete", None)
        if remove is None:
            return self.texts("cannot_delete", engine=engine.label)
        if close and (why := self._closed_first(engine, full)):
            return why
        return self.texts.say(remove(full), engine)

    def dispatch(
        self,
        text: str,
        *,
        wait: int | None = None,
        fork: bool = False,
        audience: str = "",
        plain: bool = False,
        model: str = "",
        effort: str = "",
    ) -> str:
        """Route ``"<sid> [instruction]"`` to its engine and return the answer as text.

        ``plain`` sends the words as they are: no reply directive, for a person who reads the
        answer where it is written rather than in a channel. ``model``
        and ``effort`` are what a closed session goes on with: :meth:`model_refusal` says first
        whether it can."""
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
            suffix="" if plain else self.suffix(audience),
            **({"model": model} if model else {}),
            **({"effort": effort} if effort else {}),
        )
        return self.texts.say(answer, engine)

    def model_refusal(self, sid: str) -> str:
        """Why a message to ``sid`` cannot choose its model; ``""`` when it can. An open one is
        typed into: its model is changed in its own program."""
        found = self.owner(sid)
        if not found:
            return self._not_found(sid)
        engine, full = found
        if not getattr(engine, "chooses_model", False):
            return self.texts("cannot_model", engine=engine.label)
        return self.texts("model_open", short=full[:8]) if engine.live_pid(full) else ""

    def switch(self, sid: str, model: str, effort: str) -> dict[str, Any]:
        """Another model or effort for an open session: ``{open, switched, result}``. A closed one
        has nothing to switch: they go with its next message (``dispatch``)."""
        found = self.owner(sid)
        if not found:
            raise NotFoundError(self._not_found(sid))
        engine, full = found
        if not engine.live_pid(full):
            return {"open": False, "switched": False, "result": ""}
        give = getattr(engine, "switch_open", None)
        if give is None:
            return {
                "open": True,
                "switched": False,
                "result": self.texts("cannot_switch", engine=engine.label),
            }
        done, words = give(full, model, effort)
        return {"open": True, "switched": done, "result": self.texts.say(words, engine)}

    def answer(self, sid: str, form: str, answers: Any) -> dict[str, Any]:
        """Answer the form an open session shows: ``{answered, half, result}``. ``half``: part went
        in and it did not end, so somebody has to finish it in the terminal."""
        found = self.owner(sid)
        if not found:
            raise NotFoundError(self._not_found(sid))
        engine, full = found
        give = getattr(engine, "answer_form", None)
        if give is None:
            words = self.texts("cannot_answer", engine=engine.label)
            return {"answered": False, "half": False, "result": words}
        answered, half, words = give(full, form, answers)
        return {"answered": answered, "half": half, "result": self.texts.say(words, engine)}

    def approve(self, sid: str, call: str, allow: bool) -> dict[str, Any]:
        """Allow, this once, or refuse the call ``call`` an open session asks permission for:
        ``{done, allowed, result}``."""
        found = self.owner(sid)
        if not found:
            raise NotFoundError(self._not_found(sid))
        engine, full = found
        give = getattr(engine, "answer_permission", None)
        if give is None:
            words = self.texts("cannot_approve", engine=engine.label)
            return {"done": False, "allowed": allow, "result": words}
        done, words = give(full, call, allow)
        return {"done": done, "allowed": allow, "result": self.texts.say(words, engine)}

    def mode_words(self, engine: Engine, full: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
        """Completes what an engine says a session is doing: why its mode is not changed from
        here, in this manager's words. A worker's never is."""
        worker = self.worker_of(full)
        fixed = self.texts("mode_worker", short=full[:8], worker=worker) if worker else ""

        def complete(now: dict[str, Any]) -> dict[str, Any]:
            if not (mode := now.get("mode")):
                return now
            if fixed:
                return {**now, "mode": {**mode, "offered": [], "why": fixed}}
            why = mode.get("why")
            return {**now, "mode": {**mode, "why": self.texts.say(why, engine)}} if why else now

        return complete

    def mode(self, sid: str, wanted: str) -> dict[str, Any]:
        """Another permission mode for an open session: ``{changed, mode, result}``, ``mode`` as
        read back. A worker keeps its profile's: it would be started again in it."""
        found = self.owner(sid)
        if not found:
            raise NotFoundError(self._not_found(sid))
        engine, full = found
        give = getattr(engine, "change_mode", None)
        if give is None:
            words = self.texts("cannot_mode", engine=engine.label)
            return {"changed": False, "mode": "", "result": words}
        if worker := self.worker_of(full):
            words = self.texts("mode_worker", short=full[:8], worker=worker)
            return {"changed": False, "mode": "", "result": words}
        changed, now, words = give(full, wanted)
        return {"changed": changed, "mode": now, "result": self.texts.say(words, engine)}

    def models_in(self, engine: Engine, cwd: Path) -> dict[str, Any]:
        """What a session of ``engine`` in ``cwd`` can run on: ``{default, models}``, where
        ``default`` (``""``: the program does not say) is what it gets when nobody chooses."""
        read = getattr(engine, "models_in", None)
        found = dict(read(cwd)) if read else {"default": "", "models": []}
        return {**found, "default": self.settings["new_session_model"] or found["default"]}

    def skills(self, engine: Engine, cwd: Path) -> list[dict[str, str]]:
        """What a person can call by name in a session of ``engine`` in ``cwd``."""
        read = getattr(engine, "skills", None)
        return [dict(s) for s in read(cwd)] if read else []

    def folders(self) -> list[dict[str, Any]]:
        """Where a session may start unattended: each folder some engine was told to trust, and
        which ones; the last worked in first, then by path."""
        trusting: dict[str, list[str]] = {}
        for engine in self.engines():
            for path in getattr(engine, "trusted", list)():
                trusting.setdefault(str(path), []).append(engine.key)
        used: dict[str, float] = {}
        for row in self.list_all(limit=200):
            path = str(row.get("project") or "")
            used[path] = max(used.get(path, 0.0), float(row.get("updated_at") or 0.0))
        return [
            {"path": path, "engines": trusting[path], "used_at": used.get(path)}
            for path in sorted(trusting, key=lambda p: (-used.get(p, 0.0), p))
        ]

    def start(
        self,
        engine: Engine,
        prompt: str,
        *,
        model: str = "",
        effort: str = "",
        terminal: str = "",
        cwd: Path | None = None,
        audience: str = "",
        plain: bool = False,
    ) -> tuple[str | None, str, str | None]:
        """Open a new session; ``(id, where, answer)``, ``answer`` ``None`` if it comes later."""
        sid, where, answer = engine.start(
            prompt,
            cwd or self.settings.new_session_cwd,
            model=model or self.settings["new_session_model"],
            terminal=terminal or self.settings["new_session_terminal"],
            suffix="" if plain else self.suffix(audience),
            **({"effort": effort} if effort else {}),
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
