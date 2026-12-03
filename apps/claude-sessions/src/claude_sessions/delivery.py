"""Giving an instruction to a Claude session, and starting new ones.

* ``claude --resume`` is **cwd-scoped**: it must run from the session's own project
  directory, which is read back from the transcript's ``cwd`` field.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import time
import uuid
from pathlib import Path

import terminals

from claude_sessions import config, live, paths, transcripts


def classify_issue(text: str) -> str | None:
    """Turn a known CLI failure into an explanation, in Spanish, for the conversation.

    These three cover almost every "it stopped answering" report:
    a suspended machine dropping the login, the account's session limit, and the
    "No conversation found" that really means "that session is still open".
    """
    body = text or ""
    if "Please run /login" in body or "Invalid authentication credentials" in body:
        return (
            "⚠️ La sesión necesita re-login (`/login`) — probablemente la PC se suspendió "
            "y se cayó la autenticación. Re-loguea y reintenta."
        )
    lowered = body.lower()
    if "session limit" in lowered or "hit your session limit" in lowered:
        reset = body.split("resets", 1)[1].strip() if "resets" in body else ""
        when = f" (se restablece {reset})" if reset else ""
        return (
            f"⚠️ Se alcanzó el límite de sesión de la cuenta{when}. "
            "No es un fallo del script; reintenta cuando se restablezca."
        )
    if "No conversation found" in body:
        return (
            "⚠️ No pude responder a esa sesión con `claude --resume`: o está **abierta/viva** "
            "(no se puede resumir mientras corre — hay que inyectar en su terminal), o se "
            "cerró/crasheó (p.ej. por suspensión). Reábrela, usa otra sesión, o `--fork`."
        )
    return None


def wait_for_new_response(
    full_sid: str,
    prev: str | None,
    *,
    timeout: float | None = None,
    interval: int = 3,
) -> str:
    """Poll the transcript until a NEW last response appears and the session is idle."""
    deadline = time.time() + (paths.DEFAULT_WAIT if timeout is None else timeout)
    while time.time() < deadline:
        time.sleep(interval)
        current = transcripts.last_response(full_sid)
        if current and current != prev and not live.is_busy(full_sid):
            return current
    return (
        transcripts.last_response(full_sid)
        or "(sin respuesta nueva — ¿la sesión recibió la instrucción?)"
    )


def resume(
    full_sid: str,
    instruction: str,
    *,
    fork: bool = False,
    suffix: str = "",
    timeout: int | None = None,
) -> tuple[int, str]:
    """Run ``claude --resume <sid> -p <instruction>`` from the session's own project.

    ``--fork-session`` branches a new session id, which is the only way to drive a target
    that is still open in a terminal without injecting into it.
    """
    limit = paths.RESUME_TIMEOUT if timeout is None else timeout
    transcript = transcripts.find_session(full_sid)
    prompt = instruction + suffix
    command = [
        paths.CLAUDE_BIN,
        "--resume",
        full_sid,
        *(["--fork-session"] if fork else []),
        "-p",
        prompt,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=limit,
            cwd=transcripts.session_cwd(transcript),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        return 3, "claude CLI no está en el PATH"
    except subprocess.TimeoutExpired:
        return 3, f"claude excedió el tiempo ({limit}s)"
    out = (result.stdout or "").strip() or (result.stderr or "").strip() or "(sin salida)"
    issue = classify_issue(out)
    return (0 if issue else result.returncode), (issue or out)


def dispatch(
    sid: str,
    instruction: str,
    *,
    wait_timeout: float | None = None,
    fork: bool = False,
    suffix: str = "",
) -> tuple[int, str]:
    """Route an instruction to a Claude session and return ``(exit_code, text)``.

    * live session  -> inject into its terminal, then wait for the new answer;
    * closed session -> ``claude --resume`` from the session's project;
    * bare id (empty instruction) -> that session's last response.

    Nothing is posted here, which is what lets a CLI and a conversation share one policy.
    Exit codes: 0 ok · 2 session not found · 3 runtime error.
    """
    transcript = transcripts.find_session(sid)
    if not transcript:
        return 2, f"No se encontró la sesión: '{sid}'"
    full_sid = transcript.stem
    if not instruction:
        return 0, transcripts.last_response(full_sid) or "(no hay respuesta previa en esa sesión)"

    pid = live.live_pid(full_sid)
    if pid:
        previous = transcripts.last_response(full_sid)
        ok, info = live.send_live(pid, instruction)
        if not ok:
            return 3, f"No pude inyectar en la sesión viva: {info}"
        answer = wait_for_new_response(full_sid, previous, timeout=wait_timeout)
        return 0, classify_issue(answer) or answer
    return resume(full_sid, instruction, fork=fork, suffix=suffix)


def open_terminal_session(
    prompt: str,
    cwd: Path,
    *,
    model: str = "",
    terminal: str = "auto",
    mode: str = "",
) -> tuple[str | None, str]:
    """Open a NEW **live** Claude session in a real terminal; returns ``(sid, where)``.

    The session id is generated up front and passed as ``--session-id`` so the caller can
    report it immediately, before Claude has written anything. ``terminal="auto"`` targets
    a new VS Code tab through the extension when VS Code is running, else a Konsole
    window — both of which :func:`send_live` can inject into later, unlike a headless
    ``claude -p`` session. An empty ``model`` or ``mode`` is the configured one.
    """
    sid = str(uuid.uuid4())
    found = config.load()
    command = shlex.join(
        [paths.CLAUDE_BIN, "--permission-mode", mode or found["permission_mode"]]
        + ["--session-id", sid]
    )
    model = model or found["model"]
    if model:
        command += f" --model {shlex.quote(model)}"
    command += f" {shlex.quote(prompt)}"

    ok, where = terminals.open_terminal(command, cwd, name=f"claude {sid[:8]}", terminal=terminal)
    return (sid if ok else None), where


def create_headless(prompt: str, cwd: Path, model: str = "") -> tuple[str | None, str]:
    """Create a fresh headless session (``claude -p``); returns ``(session_id, answer)``.

    Headless sessions have no terminal, so they never show as live — they can only be
    resumed later by id. Use :func:`open_terminal_session` when the session should be
    visible and injectable.
    """
    command = [paths.CLAUDE_BIN, "-p", prompt, "--output-format", "json"]
    model = model or config.get("model")
    if model:
        command += ["--model", model]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=paths.RESUME_TIMEOUT,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        data = json.loads(result.stdout or "{}")
    except (json.JSONDecodeError, OSError, subprocess.TimeoutExpired) as exc:
        return None, f"No pude crear la sesión: {exc}"
    return data.get("session_id"), (data.get("result") or "(sin salida)")
