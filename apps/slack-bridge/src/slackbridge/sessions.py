"""One dispatch policy shared by the CLI, the slash commands and the message listener.

* ``<sid> <instruction>`` goes to the engine that knows the id (:mod:`slackbridge.engines`);
* a **bare id** returns that session's last response and runs nothing;
* ``<sid> stop|close|compact|clear`` are control words, not instructions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from slackbridge import engines

DEFAULT_WAIT = 180
"""Seconds to wait for a live session's new answer after injecting an instruction."""
REPLY_DIRECTIVE = "\n\n(Responde de forma concisa en español para enviar por Slack.)"

STOP_WORDS = frozenset({"stop", "cancel", "detener", "parar", "cancelar"})
CLOSE_WORDS = frozenset({"close", "cerrar", "kill", "terminar", "quit", "exit"})
COMPACT_WORDS = frozenset({"compact", "compactar"})
COMPACT_CMD = "/compact"
"""The actual TUI command injected to compact a live session's context."""
CLEAR_WORDS = frozenset({"clear", "limpiar"})
CLEAR_CMD = "/clear"
"""The actual TUI command injected to clear a live session's context."""


def matches(row: dict[str, Any], query: str) -> bool:
    """Case-insensitive AND-match of a free-text query against title/id/project."""
    haystack = " ".join(str(row.get(k, "")) for k in ("title", "short", "sid", "project")).lower()
    return all(term in haystack for term in query.lower().split())


def list_all(
    *,
    project: Path | None = None,
    all_projects: bool = True,
    live_only: bool = False,
    active_only: bool = False,
    engine: str = "all",
    limit: int = 10,
    query: str = "",
) -> list[dict[str, Any]]:
    """Merged session rows of every engine, each tagged with ``engine``.

    ``live_only`` keeps just the sessions confirmed open in a terminal. ``active_only`` is
    the cross-engine view used by Slack: Claude rows need a PID and Codex rows need its
    recent-activity heuristic. The unrestricted view includes closed transcripts.
    """
    rows: list[dict[str, Any]] = []
    for plugin in engines.installed():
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
        # Named Codex threads are visible in Agent Center even when they are waiting
        # for the next prompt. Keep those rows so Slack can address the same named
        # sessions instead of showing only recently modified transcripts.
        rows = [r for r in rows if r.get("pid") or r.get("status") == "busy" or r.get("name")]
    if query:
        rows = [r for r in rows if matches(r, query)]
    return rows


def is_live(sid: str) -> bool:
    """True when the session has a live process (open in a terminal)."""
    found = engines.owner(sid)
    return bool(found and found[0].live_pid(found[1]))


def last_response(sid: str) -> str:
    """The session's current last answer, read-only and safe to poll. ``""`` when unknown."""
    found = engines.owner(sid)
    return found[0].last_response(found[1]) if found else ""


def stop(sid: str) -> str:
    """Interrupt the current generation (ESC). Only a live session can be interrupted."""
    found = engines.owner(sid)
    if not found:
        return f"No se encontró la sesión: '{sid}'"
    engine, full = found
    pid = engine.live_pid(full)
    if not pid:
        return f"La sesión {full[:8]} no está viva (no hay proceso que interrumpir)."
    ok, info = engine.interrupt(pid)
    return f"⏹️ Interrupción enviada a {full[:8]} ({info})" if ok else info


def close(sid: str) -> str:
    """Terminate the session's process (SIGTERM then SIGKILL)."""
    found = engines.owner(sid)
    if not found:
        return f"No se encontró la sesión: '{sid}'"
    engine, full = found
    pid = engine.live_pid(full)
    if not pid:
        return f"La sesión {full[:8]} no está viva (no hay proceso que cerrar)."
    ok, info = engine.close(pid)
    return f"🗙 Sesión {full[:8]} cerrada ({info})" if ok else info


def _worker_of(sid: str) -> str | None:
    """The route worker whose recorded session is ``sid``: its next launch resumes it."""
    from slackbridge import alerts, config

    cfg = config.load()
    store = alerts.store_for(cfg)
    names = {route.session for route in cfg.routes()}
    return next((n for n in sorted(names) if store.worker_session(n) == sid), None)


def archive(sid: str) -> str:
    """Archive an inactive session without deleting its transcript."""
    found = engines.owner(sid)
    if not found:
        return f"No se encontró la sesión: '{sid}'"
    engine, full = found
    worker = _worker_of(full)
    if worker:
        return f"No se puede archivar `{full[:8]}`: es la sesión del worker `{worker}`."
    return engine.archive(full)


def dispatch(text: str, *, wait_timeout: int = DEFAULT_WAIT, fork: bool = False) -> str:
    """Route ``"<sid> [instruction]"`` to its engine and return the answer as text."""
    parts = text.split(None, 1)
    if not parts:
        return "Uso: `<sessionId> <instrucción>`"
    sid = parts[0]
    instruction = parts[1].strip() if len(parts) > 1 else ""

    if instruction:
        word = instruction.lower()
        if word in STOP_WORDS:
            return stop(sid)
        if word in CLOSE_WORDS:
            return close(sid)
        if word in COMPACT_WORDS:
            instruction = COMPACT_CMD  # inject the real TUI command
        if word in CLEAR_WORDS:
            instruction = CLEAR_CMD  # inject the real TUI command

    found = engines.owner(sid)
    if not found:
        return f"No se encontró la sesión: '{sid}'"
    engine, full = found
    return engine.dispatch(full, instruction, wait=wait_timeout, fork=fork, suffix=REPLY_DIRECTIVE)


def health() -> dict[str, Any]:
    """Liveness probe of every engine: ``<key>_ok``, plus ``live`` open sessions.

    The watchdog alerts on ``claude_ok`` flipping false, which is what a post-suspend
    logout looks like.
    """
    return {
        **{f"{engine.key}_ok": engine.healthy() for engine in engines.installed()},
        "live": len(list_all(all_projects=True, live_only=True, engine="claude", limit=100)),
    }
