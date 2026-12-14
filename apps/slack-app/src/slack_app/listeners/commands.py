"""Slash commands.

``/sessions [live] [texto]``  list recorded sessions as cards (``live`` filters terminals)
``/sessions health``         daemon status: uptime, every engine, live session count
``/process <sid> <instr>``   dispatch an instruction to the engine that knows it
``/process <sid>``           that session's last response — runs nothing
``/process <sid> stop|close|compact``  control words
``/new [model] <prompt>``  open a new live session

Every callback ``ack()``s inside Slack's 3-second budget and does the slow work on a
background thread; a dispatch can take minutes, and a late ack shows the user
"operation_timeout" even when the work succeeded.
"""

from __future__ import annotations

import threading
import time
from logging import Logger
from typing import Any

from slack_bolt import Ack, App, Respond
from slackbridge.surface import Surface

from slack_app.blocks import NOTIFY_CAP, result_blocks, sessions_blocks

STARTED = time.time()
COMMANDS = {
    "sessions": ("Sesiones: lista, estado y ayuda", "[live|all|health|help] [texto]"),
    "process": ("Una instrucción a una sesión, o su última respuesta", "<sesión> [instrucción]"),
    "new": ("Una sesión nueva", "[modelo] <prompt>"),
}
"""Each command: what it does and how it is used, as Slack shows it while typing."""
NO_ENGINE = "No hay ningún agente instalado."


def uptime() -> str:
    """Process uptime as ``"2h 5m"`` / ``"5m"``."""
    seconds = int(time.time() - STARTED)
    hours, minutes = seconds // 3600, (seconds % 3600) // 60
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def help_text(surface: Surface) -> str:
    names = surface.names()
    listed, asked = " y ".join(reversed(names)), "; si no, ".join(names)
    engine = surface.engine
    opens = f" {engine.key.capitalize()}" if engine else ""
    listing, process, new = map(surface.command, COMMANDS)
    return (
        "*Comandos de sesiones*\n"
        f"`{listing} [live] [texto]` — muestra sesiones registradas ({listed}); "
        "`live`=solo terminales abiertos · `texto`=filtra por título/id\n"
        f"`{process} <sid> <instrucción>` — despacha a una sesión ({asked})\n"
        f"`{process} <sid>` — muestra la *última respuesta* de esa sesión (sin ejecutar nada)\n"
        f"`{process} <sid> stop` — interrumpe la generación actual (ESC)\n"
        f"`{process} <sid> close` — cierra/termina el proceso de la sesión\n"
        f"`{process} <sid> compact` — compacta el contexto de la sesión (`/compact`)\n"
        f"`{new} {_models(surface)}<prompt>` — crea una sesión{opens} nueva (modelo opcional)\n"
        f"`{listing} health` — estado del daemon (uptime, CLIs, sesiones vivas)"
    )


def _models(surface: Surface) -> str:
    return f"[{'|'.join(surface.models)}] " if surface.models else ""


ALL_KEYWORDS = frozenset({"all", "todos", "todas"})
LIVE_KEYWORDS = frozenset({"live", "active", "activas", "activos"})
RESERVED = ALL_KEYWORDS | LIVE_KEYWORDS


def _bg(fn: Any) -> None:
    threading.Thread(target=fn, daemon=True).start()


def sessions_command(
    ack: Ack,
    command: dict[str, Any],
    respond: Respond,
    logger: Logger,
    surface: Surface,
) -> None:
    """List sessions, or report daemon health."""
    ack()
    if not surface.allowed(command.get("user_id")):
        respond("⛔ No autorizado.")
        return
    arg = (command.get("text") or "").strip()
    lowered = arg.lower()
    if lowered.startswith("help"):
        respond(help_text(surface))
        return
    if lowered.startswith(("health", "salud")):

        def health_work() -> None:
            state = surface.sessions.health()
            icons = " · ".join(
                f"{'🟢' if state[f'{e.key}_ok'] else '🔴'} {e.key.capitalize()} CLI"
                for e in surface.sessions.engines()
            )
            respond(
                f"*Salud del daemon* · uptime {uptime()}\n"
                f"{icons} · "
                f"🖥️ {state['live']} sesión(es) con terminal abierto"
            )

        _bg(health_work)
        return

    tokens = arg.split()
    all_flag = any(t.lower() in ALL_KEYWORDS for t in tokens)
    live_only = any(t.lower() in LIVE_KEYWORDS for t in tokens)
    active_only = live_only or not all_flag
    query = " ".join(t for t in tokens if t.lower() not in RESERVED)
    filt = {"all": all_flag, "live": live_only, "query": query}

    def work() -> None:
        rows = surface.rows(
            live_only=live_only,
            active_only=active_only,
            query=query,
            limit=50,
        )
        if not rows:
            if query:
                respond(f"Ninguna sesión coincide con _{query}_.")
            elif live_only:
                respond("No hay sesiones abiertas en un terminal ahora mismo.")
            else:
                respond("No hay sesiones.")
            return
        label = f"{len(rows)} sesiones" + (f" · _{query}_" if query else "")
        channel = command.get("channel_id")
        if not channel:
            respond({"blocks": sessions_blocks(rows, filt), "text": label})
            return
        try:
            surface.slack(
                "chat.postMessage", channel=channel, blocks=sessions_blocks(rows, filt), text=label
            )
        except Exception as exc:
            logger.error("sessions chat_postMessage failed: %s", exc)
            respond({"blocks": sessions_blocks(rows, filt), "text": label})

    _bg(work)


def process_command(
    ack: Ack, command: dict[str, Any], respond: Respond, logger: Logger, surface: Surface
) -> None:
    """Dispatch an instruction to a session (or show its last response)."""
    process = surface.command("process")
    text = (command.get("text") or "").strip()
    lone_id = len(text.split()) == 1
    ack("🔎 Buscando última respuesta…" if lone_id else "⏳ Procesando…")
    if not surface.allowed(command.get("user_id")):
        respond("⛔ No autorizado.")
        return

    def work() -> None:
        if not text:
            respond(
                f"Uso: `{process} <sessionId> <instrucción>` — o solo `{process} <sessionId>` "
                "para la última respuesta · `<sessionId> stop` · `<sessionId> close`."
            )
            return
        sid = text.split()[0]
        out = surface.dispatch(text)
        respond({"text": out[:NOTIFY_CAP], "blocks": result_blocks(sid, out)})

    _bg(work)


def new_command(
    ack: Ack, command: dict[str, Any], respond: Respond, logger: Logger, surface: Surface
) -> None:
    """Open a new live session in a terminal, optionally on a named model."""
    ack("⏳ Creando sesión…")
    if not surface.allowed(command.get("user_id")):
        respond("⛔ No autorizado.")
        return
    raw = (command.get("text") or "").strip()
    parts = raw.split(None, 1)
    model = parts[0].lower() if parts and parts[0].lower() in surface.models else ""
    prompt = parts[1].strip() if (model and len(parts) > 1) else raw

    def work() -> None:
        if not prompt:
            respond(f"Uso: `{surface.command('new')} {_models(surface)}<prompt inicial>`")
            return
        engine = surface.engine
        if engine is None:
            respond(NO_ENGINE)
            return
        sid, where, _ = surface.sessions.start(engine, prompt, model=model, audience=surface.label)
        if not sid:
            respond(where[:3500])
            return
        respond(
            {
                "text": f"Sesión {sid[:8]} abierta en {where}",
                "blocks": result_blocks(
                    sid,
                    f"🆕 *Sesión nueva* `{sid[:8]}` abierta en *{where}* con tu consulta. "
                    "Sigue aquí o en la terminal.",
                ),
            }
        )

    _bg(work)


def register(app: App, surface: Surface) -> None:
    """Register ``/sessions``, ``/process`` and ``/new``."""

    @app.command(surface.command("sessions"))
    def _sessions(ack: Ack, command: dict[str, Any], respond: Respond, logger: Logger) -> None:
        sessions_command(ack, command, respond, logger, surface)

    @app.command(surface.command("process"))
    def _process(ack: Ack, command: dict[str, Any], respond: Respond, logger: Logger) -> None:
        process_command(ack, command, respond, logger, surface)

    @app.command(surface.command("new"))
    def _new(ack: Ack, command: dict[str, Any], respond: Respond, logger: Logger) -> None:
        new_command(ack, command, respond, logger, surface)
