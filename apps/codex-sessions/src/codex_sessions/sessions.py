"""Codex sessions: transcript parsing and ``codex exec resume`` dispatch.

Ported from ``scripts/utils/sessions/codex_sessions.py``. What the legacy script learned:

* Codex stores one JSONL per session under ``~/.codex/sessions`` (``CODEX_HOME``
  overrides the root). The session id is in the ``session_meta`` record and, redundantly,
  in the filename — the filename is the fallback when the record is missing.
* Transcripts mix two record shapes: ``event_msg`` (``user_message`` / ``agent_message`` /
  ``task_complete``) and ``response_item`` (``role`` + ``content`` blocks). Both must be
  read or the last answer comes back empty for half the sessions.
* The first user message is usually **not** the human's prompt: Codex injects
  ``<environment_context>``, ``<permissions instructions>``, the AGENTS.md preamble and so
  on first. :func:`_is_user_prompt` skips those so the listing shows a real title.
* There is **no process <-> session mapping** for Codex (unlike ``claude agents``), so
  liveness is an mtime heuristic and Codex rows are omitted from the "live" view.
* Resuming needs ``codex exec resume --all <sid> <prompt>`` run from the session's own
  ``cwd``; creating one needs ``codex exec --json`` so the new thread id can be parsed
  back out of the event stream (``thread.started``).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import terminals

CODEX_BIN = os.environ.get("CODEX_BIN", "codex")
"""The Codex entry point. Overridable: it installs under a versioned nvm bin."""

CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
SESSIONS_DIR = CODEX_HOME / "sessions"

UUID_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
FOLLOW_UP_RE = re.compile(r"needs_follow_up=(true|false)")

RESUME_TIMEOUT = 900

_TECHNICAL_PREFIXES = (
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "<skills_instructions>",
    "<apps_instructions>",
    "<tools>",
    "# AGENTS.md instructions",
    "# AGENTS Guide",
)


@dataclass(frozen=True)
class CodexSession:
    """One parsed Codex transcript."""

    sid: str
    path: Path
    cwd: str | None
    started_at: str | None
    model: str | None
    originator: str | None
    first_user: str
    last_response: str
    mtime: float


def shorten(text: str, limit: int = 70) -> str:
    """Collapse whitespace and truncate for a one-line title."""
    clean = " ".join((text or "").split())
    return clean[: limit - 3] + "..." if len(clean) > limit else clean


def _is_user_prompt(text: str) -> bool:
    """False for Codex's injected context blocks, so the title is the human's prompt."""
    clean = (text or "").lstrip()
    return bool(clean) and not clean.startswith(_TECHNICAL_PREFIXES)


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts = [
        item["text"]
        for item in content
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ]
    return "\n".join(p for p in parts if p).strip()


def parse_session(path: Path) -> CodexSession | None:
    """Parse one transcript; ``None`` when it is unreadable or has no session id."""
    match = UUID_RE.search(path.name)
    sid = match.group(1) if match else None
    cwd = started_at = model = originator = None
    first_user = last_response = ""

    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rtype = record.get("type")
                raw_payload = record.get("payload")
                payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}

                if rtype == "session_meta":
                    sid = payload.get("id") or sid
                    cwd = payload.get("cwd") or cwd
                    started_at = payload.get("timestamp") or started_at
                    originator = payload.get("originator") or originator
                    raw_git = payload.get("git")
                    git: dict[str, Any] = raw_git if isinstance(raw_git, dict) else {}
                    model = payload.get("model") or model or git.get("model")
                elif rtype == "turn_context":
                    cwd = payload.get("cwd") or cwd
                    model = payload.get("model") or model
                elif rtype == "event_msg":
                    ptype = payload.get("type")
                    if ptype == "user_message" and not first_user:
                        message = payload.get("message") or ""
                        if _is_user_prompt(message):
                            first_user = message
                    elif ptype == "agent_message":
                        last_response = payload.get("message") or last_response
                    elif ptype == "task_complete":
                        last_response = payload.get("last_agent_message") or last_response
                elif rtype == "response_item" and payload.get("type") == "message":
                    role = payload.get("role")
                    text = _content_text(payload.get("content"))
                    if role == "user" and not first_user and _is_user_prompt(text):
                        first_user = text
                    elif role == "assistant" and text:
                        last_response = text
    except OSError:
        return None

    if not sid:
        return None
    return CodexSession(
        sid=sid,
        path=path,
        cwd=cwd,
        started_at=started_at,
        model=model,
        originator=originator,
        first_user=first_user,
        last_response=last_response,
        mtime=path.stat().st_mtime,
    )


_cache: dict[Path, tuple[tuple[int, int], CodexSession | None]] = {}


def _parsed(path: Path) -> CodexSession | None:
    """:func:`parse_session`, re-read only when the file changed (they reach 50+ MB)."""
    try:
        stat = path.stat()
    except OSError:
        return None
    version = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(path)
    if cached is None or cached[0] != version:
        cached = (version, parse_session(path))
        _cache[path] = cached
    return cached[1]


def load_sessions() -> list[CodexSession]:
    """Every parseable Codex session, newest first."""
    if not SESSIONS_DIR.is_dir():
        return []
    sessions = [s for p in SESSIONS_DIR.rglob("*.jsonl") if (s := _parsed(p))]
    sessions.sort(key=lambda s: s.mtime, reverse=True)
    return sessions


def thread_metadata() -> dict[str, dict[str, Any]]:
    """Read Codex's optional local index for names and archive state.

    The JSONL transcript is the portable source for dispatch.  Codex's desktop/TUI
    names live in its SQLite state, so Slack listings need this small read-only join
    to show names such as ``my-project`` and ``support``.
    """
    databases = sorted(
        CODEX_HOME.glob("state_*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for database in databases:
        try:
            with sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1) as connection:
                rows = connection.execute("SELECT id, name, archived, updated_at_ms FROM threads")
                return {
                    str(sid): {
                        "name": str(name or ""),
                        "archived": bool(archived),
                        "updated_at_ms": int(updated_at_ms or 0),
                    }
                    for sid, name, archived, updated_at_ms in rows
                }
        except (OSError, sqlite3.Error):
            continue
    return {}


def archive_session(sid: str) -> str:
    """Archive a Codex thread in its local index without deleting its transcript."""
    databases = sorted(
        CODEX_HOME.glob("state_*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for database in databases:
        try:
            with sqlite3.connect(f"file:{database}?mode=rw", uri=True, timeout=2) as connection:
                cursor = connection.execute(
                    "UPDATE threads SET archived = 1, archived_at = ? WHERE id = ?",
                    (int(time.time()), sid),  # seconds, as Codex writes it
                )
                if cursor.rowcount:
                    connection.commit()
                    return f"📦 Sesión `{sid[:8]}` archivada (el transcript no se borró)."
        except (OSError, sqlite3.Error):
            continue
    return f"No encontré la sesión Codex `{sid[:8]}` para archivarla."


def active_turns() -> dict[str, bool]:
    """Read Codex's last turn state for each thread, when its local log exists.

    Transcript mtimes stop changing while Codex waits on the model or a tool, so they
    cannot distinguish an idle terminal from a turn that is still processing. The
    session-turn log records ``needs_follow_up`` for exactly that distinction.
    """
    database = CODEX_HOME / "logs_2.sqlite"
    if not database.is_file():
        return {}
    try:
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=1) as connection:
            rows = connection.execute(
                """
                SELECT feedback_log_body
                FROM logs
                WHERE target = 'codex_core::session::turn'
                  AND feedback_log_body IS NOT NULL
                ORDER BY id DESC
                LIMIT 5000
                """
            )
            result: dict[str, bool] = {}
            for (body,) in rows:
                if not isinstance(body, str):
                    continue
                thread = re.search(r"thread_id=([0-9a-f-]{36})", body)
                states = FOLLOW_UP_RE.findall(body)
                if thread and states and thread.group(1) not in result:
                    # Codex may log the field twice in one record; the final value is
                    # the authoritative one for that turn.
                    result[thread.group(1)] = states[-1] == "true"
            return result
    except (OSError, sqlite3.Error):
        return {}


def _codex_processes() -> list[tuple[int, str, float]]:
    """Return interactive Codex processes as ``(pid, cwd, start_epoch)`` tuples."""
    if not Path("/proc").is_dir():
        return []
    try:
        ticks = os.sysconf("SC_CLK_TCK")
        with Path("/proc/stat").open(encoding="utf-8") as handle:
            boot = next(float(line.split()[1]) for line in handle if line.startswith("btime "))
    except (OSError, StopIteration, ValueError):
        return []

    found: list[tuple[int, str, float]] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            raw_args = (entry / "cmdline").read_bytes().split(b"\0")
            args = [arg.decode(errors="replace") for arg in raw_args if arg]
            if not args or Path(args[0]).name not in {"codex", "codex-linux-sandbox"}:
                continue
            if any(arg in {"app-server", "app-server-daemon", "exec"} for arg in args[1:]):
                continue
            stat = (entry / "stat").read_text(encoding="utf-8")
            start_ticks = int(stat.rsplit(")", 1)[1].split()[19])
            cwd = str((entry / "cwd").resolve())
        except (OSError, ValueError, IndexError):
            continue
        found.append((pid, cwd, boot + start_ticks / ticks))
    return found


START_WINDOW = 120.0
"""A client writes its thread's first marker at most this long after it starts."""
CLOCK_SLACK = 5.0

Process = tuple[int, str, float]


def _markers(s: CodexSession) -> list[float]:
    """When a client of this thread is known to have started it or resumed it."""
    epochs: list[float] = []
    if s.started_at:
        with contextlib.suppress(TypeError, ValueError):
            epochs.append(datetime.fromisoformat(s.started_at.replace("Z", "+00:00")).timestamp())
    # ``codex resume --last`` starts a new client long after the thread's original
    # session_meta timestamp. Codex writes a shell snapshot for the resumed thread,
    # whose mtime is the reliable client-start marker in that case.
    for snapshot in CODEX_HOME.glob(f"shell_snapshots/{s.sid}.*.sh"):
        with contextlib.suppress(OSError):
            epochs.append(snapshot.stat().st_mtime)
    return epochs


def match_clients(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    """``{session id: pid}`` for the pairs that can only be each other.

    The pid is typed into and killed, so a guess is worse than nothing: a client that could
    be two sessions, or a session that could be two clients, is left out. A marker never
    predates its client, which rules out a closed session and the next client opened.
    """
    by_session: dict[str, set[int]] = {}
    by_pid: dict[int, set[str]] = {}
    for s in sessions:
        if not s.cwd:
            continue
        cwd, marks = str(Path(s.cwd).resolve()), _markers(s)
        for pid, where, started in processes:
            if where == cwd and any(-CLOCK_SLACK <= m - started <= START_WINDOW for m in marks):
                by_session.setdefault(s.sid, set()).add(pid)
                by_pid.setdefault(pid, set()).add(s.sid)
    return {
        sid: next(iter(pids))
        for sid, pids in by_session.items()
        if len(pids) == 1 and by_pid[next(iter(pids))] == {sid}
    }


def resolve_session(
    sid_or_prefix: str, sessions: list[CodexSession] | None = None
) -> tuple[CodexSession | None, str | None]:
    """Resolve a full id or unique prefix; returns ``(session, error)``.

    An ambiguous prefix is an error, not a silent pick — dispatching an instruction to the
    wrong session is worse than refusing.
    """
    pool = load_sessions() if sessions is None else sessions
    lookup = sid_or_prefix.strip().lower()
    if not lookup:
        return None, "empty session id"
    exact = [s for s in pool if s.sid.lower() == lookup]
    if exact:
        return exact[0], None
    prefixed = [s for s in pool if s.sid.lower().startswith(lookup)]
    if len(prefixed) == 1:
        return prefixed[0], None
    if len(prefixed) > 1:
        choices = ", ".join(s.sid[:8] for s in prefixed[:6])
        return None, f"ambiguous session prefix '{sid_or_prefix}' ({choices})"
    return None, f"session not found: '{sid_or_prefix}'"


SID_TOKEN_RE = re.compile(r"^[0-9a-f]{8}[0-9a-f-]*$")
"""A session id is at least 8 hex characters. Shorter is a word, not an id."""


def first_session_token(text: str, sessions: list[CodexSession] | None = None) -> str | None:
    """First token of ``text`` that resolves to a Codex session.

    A token must *look like* a session id before it is allowed to resolve as
    one. Without that check any unique prefix matched, so an ordinary word
    made of hex letters — ``de``, ``cafe``, ``bed``, ``dada``, all common in
    Spanish — resolved, and the rest of the thread was dispatched as an
    instruction to whatever session it happened to hit.

    The Claude side has required this since the incident; this side did not,
    and `resolve_instruction` falls through to here, so the fix was only half
    applied.
    """
    pool = load_sessions() if sessions is None else sessions
    for token in (text or "").split():
        clean = token.strip("`*,;:()[]")
        if not SID_TOKEN_RE.match(clean):
            continue
        session, _ = resolve_session(clean, pool)
        if session:
            return clean
    return None


def classify_issue(text: str) -> str | None:
    """Map a known Codex failure to a Spanish explanation for the Slack thread."""
    lowered = (text or "").lower()
    if "not authenticated" in lowered or ("login" in lowered and "codex" in lowered):
        return "Codex necesita autenticación. Ejecuta `codex login` localmente y reintenta."
    if "session not found" in lowered or "no session" in lowered:
        return "No se pudo encontrar/resumir la sesión Codex indicada."
    return None


def resume(
    session: CodexSession,
    instruction: str,
    *,
    timeout: int = RESUME_TIMEOUT,
    dry_run: bool = False,
    suffix: str = "",
) -> tuple[int, str]:
    """Run ``codex exec resume --all <sid> <prompt>`` from the session's own directory."""
    prompt = instruction.strip() + suffix
    command = [CODEX_BIN, "exec", "resume", "--all", session.sid, prompt]
    cwd = Path(session.cwd).expanduser() if session.cwd else Path.cwd()
    if not cwd.is_dir():
        cwd = Path.cwd()
    if dry_run:
        return 0, f'DRY-RUN: {" ".join(command[:-1])} "{prompt}" (cwd={cwd})'
    if not shutil.which(CODEX_BIN):
        return 3, "[error] codex CLI not found on PATH"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 3, f"[error] codex timed out ({timeout}s)"
    output = (result.stdout or "").strip() or (result.stderr or "").strip() or "(no output)"
    issue = classify_issue(output)
    return (0 if issue else result.returncode), (issue or output)


def parse_exec_json(stdout: str, stderr: str) -> tuple[str | None, str]:
    """Pull ``(thread_id, final message)`` out of a ``codex exec --json`` event stream."""
    thread_id: str | None = None
    final = ""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "thread.started":
            thread_id = event.get("thread_id") or thread_id
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            final = item.get("text") or final
    return thread_id, (final.strip() or stderr.strip() or stdout.strip() or "(no output)")


def live_pid(session: CodexSession) -> int | None:
    """PID of the interactive Codex client that has this thread open, if any.

    A thread open in a terminal is locked by that client: ``codex exec resume`` on it
    fails with ``thread-store conflict``. The caller must type into the terminal instead.
    """
    return match_clients(load_sessions(), _codex_processes()).get(session.sid)


TURN_TAIL_BYTES = 4_000_000
"""How much of a transcript's end is read to find its last turn (they reach 50+ MB)."""


def last_turn(path: Path) -> tuple[str, str, str]:
    """``(state, timestamp, final answer)`` of the newest turn in a transcript.

    ``state`` is ``"done"`` (its last turn event is ``task_complete``), ``"running"``
    (``task_started`` with no completion yet) or ``""`` when no turn event is found.
    """
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TURN_TAIL_BYTES))
            tail = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return "", "", ""
    for line in reversed(tail.splitlines()):
        if '"task_complete"' not in line and '"task_started"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload") or {}
        if payload.get("type") == "task_complete":
            return (
                "done",
                str(record.get("timestamp") or ""),
                str(payload.get("last_agent_message") or ""),
            )
        if payload.get("type") == "task_started":
            return "running", str(record.get("timestamp") or ""), ""
    return "", "", ""


def wait_for_turn(
    session: CodexSession,
    before: str,
    *,
    timeout: int = RESUME_TIMEOUT,
    interval: int = 3,
) -> str:
    """Wait until a turn started after ``before`` (a :func:`last_turn` timestamp) completes.

    Any new assistant text used to count as the answer, so Codex's first progress note
    ("Voy a empezar por…") was posted as the reply while it kept working
    (2026-12-02). Only ``task_complete`` ends a turn. On timeout the reply
    says the session is still working instead of passing off an older answer as new.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(interval)
        state, stamp, answer = last_turn(session.path)
        if state == "done" and stamp > before:
            return answer or "(la sesión terminó sin mensaje final)"
    return (
        f"⏳ Codex sigue trabajando (más de {timeout // 60} min). Responde solo "
        f"`{session.sid[:8]}` en este thread para ver su última respuesta cuando termine."
    )


COMPOSER = "›"
"""Codex draws its input line (and past prompts) with this marker; the last one is live."""


def unsent(screen: str, message: str) -> bool:
    """True while ``message`` still sits, unsent, in the Codex composer on ``screen``."""
    lines = [line.strip() for line in screen.splitlines() if line.lstrip().startswith(COMPOSER)]
    if not lines:
        return False
    composer = lines[-1][len(COMPOSER) :].strip()
    return "[Pasted Content" in composer or (bool(message) and composer.startswith(message[:30]))


def send_live(pid: int, message: str, *, dry_run: bool = False) -> tuple[bool, str]:
    """Type ``message`` into the terminal running ``pid`` and check Codex took it."""
    return terminals.send(pid, message, unsent=unsent, dry_run=dry_run)


def dispatch(
    sid: str, instruction: str, *, wait_timeout: int = RESUME_TIMEOUT, suffix: str = ""
) -> tuple[int, str]:
    """Route an instruction to a Codex session: ``(exit_code, text)``, 2 = not found.

    * open in a terminal -> typed into it: that client holds the thread, so ``codex exec
      resume`` would fail with "thread-store conflict";
    * otherwise -> ``codex exec resume``;
    * bare id -> the last response, running nothing.
    """
    session, error = resolve_session(sid)
    if not session:
        return 2, error or f"session not found: {sid!r}"
    if not instruction:
        return 0, session.last_response or "(no hay respuesta previa en esa sesión)"
    pid = live_pid(session)
    if pid:
        _, before, _ = last_turn(session.path)
        ok, info = send_live(pid, instruction)
        if not ok:
            return 3, f"No pude inyectar en la sesión Codex viva: {info}"
        return 0, wait_for_turn(session, before, timeout=wait_timeout)
    return resume(session, instruction, suffix=suffix)


def create_session(
    prompt: str,
    cwd: Path,
    *,
    timeout: int = RESUME_TIMEOUT,
    dry_run: bool = False,
    suffix: str = "",
) -> tuple[int, str | None, str]:
    """Start a new Codex session; returns ``(exit_code, thread_id, answer)``."""
    final_prompt = prompt.strip() + suffix
    command = [CODEX_BIN, "exec", "--json", final_prompt]
    if dry_run:
        return 0, None, f'DRY-RUN: {" ".join(command[:-1])} "{final_prompt}" (cwd={cwd})'
    if not shutil.which(CODEX_BIN):
        return 3, None, "[error] codex CLI not found on PATH"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 3, None, f"[error] codex timed out ({timeout}s)"
    thread_id, output = parse_exec_json(result.stdout or "", result.stderr or "")
    issue = classify_issue(output)
    return (0 if issue else result.returncode), thread_id, (issue or output)


def list_sessions(
    *,
    project: Path | None = None,
    all_projects: bool = False,
    limit: int = 10,
    active_window: int = 10,
) -> list[dict[str, Any]]:
    """Codex sessions as uniform rows (same shape as the Claude rows).

    ``pid`` is populated when a local Codex client can be matched by project and start time.
    Otherwise it remains ``None`` and the row is classified from transcript recency.
    """
    sessions = load_sessions()
    processes = _codex_processes()
    metadata = thread_metadata()
    turn_states = active_turns()
    if metadata:
        sessions = [s for s in sessions if not metadata.get(s.sid, {}).get("archived", False)]
    want = str((project or Path.cwd()).resolve())
    rows = [s for s in sessions if all_projects or s.cwd == want][:limit]
    now = time.time()
    matched = match_clients(sessions, processes)
    process_by_session = {s.sid: matched.get(s.sid) for s in rows}
    used_pids = {pid for pid in process_by_session.values() if pid is not None}
    # A resumed Codex client may have neither the original start time nor a fresh
    # shell snapshot. If the remaining session/process pairing is unambiguous for a
    # repository, use it instead of incorrectly reporting the open session inactive.
    for cwd in {s.cwd for s in rows if s.cwd}:
        pending_sessions = [s for s in rows if s.cwd == cwd and process_by_session[s.sid] is None]
        pending_processes = [p for p in processes if p[1] == cwd and p[0] not in used_pids]
        if len(pending_sessions) == len(pending_processes) == 1:
            process_by_session[pending_sessions[0].sid] = pending_processes[0][0]
            used_pids.add(pending_processes[0][0])
    return [
        {
            "engine": CODEX_BIN,
            "sid": s.sid,
            "short": s.sid[:8],
            "status": (
                "busy" if turn_states.get(s.sid, now - s.mtime <= active_window) else "idle"
            ),
            "started": time.strftime("%m-%d %H:%M", time.localtime(s.mtime)),
            "title": shorten(s.first_user or s.last_response or "(untitled)", 100),
            "project": s.cwd or "",
            "model": s.model or "",
            "pid": process_by_session[s.sid],
            "name": metadata.get(s.sid, {}).get("name", ""),
            "updated_at": s.mtime,
        }
        for s in rows
    ]
