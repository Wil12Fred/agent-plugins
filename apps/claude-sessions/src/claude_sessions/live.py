"""Running Claude sessions: which there are, and typing into one.

* ``claude agents --json --all`` is **authoritative**, not a heuristic: it returns
  ``{pid, cwd, kind, startedAt, sessionId, status}`` for every live session, which is the
  only reliable pid -> session mapping.
* A **live** session cannot be resumed. ``claude --resume`` on an open session answers
  "No conversation found", so a live session must be driven by injecting keystrokes into
  its terminal (tmux / Konsole D-Bus / the VS Code extension) instead.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from typing import Any

import terminals
from opscore.said import Said, said

from claude_sessions import paths, transcripts


def _proc_start(pid: int) -> str | None:
    """The kernel start time of ``pid`` (``/proc`` field 22): tells a reused pid apart."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def session_files() -> list[dict[str, Any]]:
    """The state files whose own process is still running."""
    found: list[dict[str, Any]] = []
    for path in sorted(paths.SESSION_FILES.glob("*.json")) if paths.SESSION_FILES.is_dir() else []:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("pid"), int):
            continue
        start = _proc_start(data["pid"])
        if start is not None and start == str(data.get("procStart")):
            found.append(data)
    return found


WAITING = "waiting"
KINDS = {
    "permission prompt": "permission",
    "sandbox request": "permission",
    "worker request": "permission",
    "input needed": "answer",
}
"""What ``waitingFor`` says is open. Any other is a ``dialog``: never dropped."""


def needs(data: dict[str, Any]) -> dict[str, Any] | None:
    """What a running session's state file says that it needs of a person, or ``None``.

    ``{kind, text, since, open}``. ``kind``: ``permission``, ``answer`` or ``dialog``; ``text``:
    what is asked, which only a background session's job file holds (``""`` otherwise); ``since``:
    epoch seconds; ``open``: a prompt is on its screen, so that typing there answers it. A
    background turn that ended asking in prose is ``idle`` and needs an ``answer``. Neither file is
    a documented interface (measured on 2.1.349): what cannot be read is left out.
    """
    waits, job = data.get("status") == WAITING, {}
    if isinstance(name := data.get("jobId"), str) and name.isalnum():
        try:
            job = json.loads((paths.CLAUDE_HOME / "jobs" / name / "state.json").read_text("utf-8"))
        except (OSError, ValueError):
            job = {}
    asks = isinstance(job, dict) and job.get("tempo") == "blocked"
    text = str(job.get("needs") or "") if asks else ""
    if not waits and not text:
        return None
    kind = KINDS.get(str(data.get("waitingFor") or ""), "dialog") if waits else "answer"
    at = data.get("statusUpdatedAt")
    return {
        "kind": kind,
        "text": " ".join(text.split()),
        "since": at / 1000 if isinstance(at, int | float) else None,
        "open": waits,
    }


def prompt_open(sid: str) -> bool:
    """A permission, a question or a menu is on the session's screen: what is typed there answers
    *it*, and an Enter may approve it."""
    return any(d.get("sessionId") == sid and d.get("status") == WAITING for d in session_files())


def prompt_is_open() -> Said:
    """Why nothing is typed into a session that asks something."""
    return said(
        "the session is asking something in its terminal: what is typed now would answer that",
        "claude.prompt_open",
    )


def session_file(pid: int) -> dict[str, Any] | None:
    """The state file of the running session ``pid``."""
    return next((d for d in session_files() if d["pid"] == pid), None)


def agents() -> list[dict[str, Any]]:
    """Live sessions, including background ones the CLI's listing omits.

    Measured 2026-12-02 (Claude Code 2.1.334): ``claude agents`` lists a background session
    only while its ``jobs/<id>`` folder exists. With that folder moved away the process kept
    working and answering, unlisted, and its supervisor reported the worker as gone.
    """
    listed = _listed_agents()
    pids = {a.get("pid") for a in listed}
    for data in session_files():
        job = data.get("jobId")
        if job and data.get("kind") == "bg" and data["pid"] not in pids:
            kept = {k: data.get(k) for k in ("pid", "name", "sessionId", "status", "cwd")}
            listed.append({**kept, "id": job, "kind": "background"})
    return listed


def _listed_agents() -> list[dict[str, Any]]:
    """``claude agents --json --all``; ``[]`` if the CLI is unavailable."""
    try:
        result = subprocess.run(
            [paths.CLAUDE_BIN, "agents", "--json", "--all"],
            capture_output=True,
            text=True,
            timeout=paths.AGENTS_TIMEOUT,
            check=False,
        )
        data = json.loads(result.stdout)
    except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return []
    if isinstance(data, list):
        return list(data)
    return list(data.get("sessions") or data.get("agents") or [])


def live_pid(full_sid: str) -> int | None:
    """PID of the terminal running ``full_sid``, or ``None`` when the session is closed."""
    for agent in agents():
        if agent.get("sessionId") == full_sid and agent.get("pid"):
            return int(agent["pid"])
    return None


def is_busy(full_sid: str) -> bool:
    """True while the session is generating: ``status == "busy"``, and its turn is not over
    (:func:`claude_sessions.transcripts.turn_over`)."""
    if not any(a.get("sessionId") == full_sid and a.get("status") == "busy" for a in agents()):
        return False
    path = transcripts.find_session(full_sid)
    return not (path and transcripts.turn_over(transcripts.tail(path)))


NEWLINE = "\x1b\r"
"""Alt+Enter: a new line in the input box, where an Enter would submit. What is typed so comes as
the person's message, with its lines; pasted, it comes as ``<pasted_content>``, which the session
reads as text that may not be the person's. So does a message of 1518 characters typed at once,
and not in the pieces of :data:`terminals.PIECE` (2.1.358, measured in tmux, Konsole and VS
Code)."""


def send_live(pid: int, message: str, *, dry_run: bool = False) -> tuple[bool, str]:
    """Type ``message`` + Enter into the terminal running the session ``pid``, with its lines."""
    return terminals.send(pid, message, dry_run=dry_run, newline=NEWLINE)


def send_keys(pid: int, keys: str) -> tuple[bool, str]:
    """Press ``keys`` + Enter in the terminal running the session ``pid``, as they are: an arrow
    in them stays a key, where :func:`send_live` would type what follows its ESC as text."""
    return terminals.send(pid, keys, keys=True)


def interrupt_live(pid: int) -> tuple[bool, str]:
    """Send ESC to stop the current generation."""
    return terminals.interrupt(pid)


def stop(sid: str) -> tuple[bool, str] | None:
    """Stop what the session ``sid`` is doing; ``None``: it does not run. The session goes on: one
    in a terminal is sent ESC, and one that answers without a terminal is interrupted, which it
    writes down as it does an ESC. Only one at work: ESC would answer a prompt, and twice on an
    idle one opens a menu."""
    file = next((d for d in session_files() if d.get("sessionId") == sid), None)
    if file is None:
        # Listed and with no file that can be read: what the listing says is all there is.
        if (pid := live_pid(sid)) is None:
            return None
        file = {"pid": pid, "status": "busy" if is_busy(sid) else "idle"}
    if file.get("status") == WAITING:
        return False, prompt_is_open()
    if file.get("status") != "busy":
        return False, said("`{short}` is not working now", "claude.not_busy", short=sid[:8])
    if file.get("entrypoint") != "sdk-cli":
        return interrupt_live(int(file["pid"]))
    try:
        os.kill(int(file["pid"]), signal.SIGINT)
    except OSError as exc:
        return False, str(exc)
    return True, "SIGINT"


def close_live(pid: int) -> tuple[bool, str]:
    """Terminate a live session's process. The tab stays open."""
    return terminals.terminate(pid)
