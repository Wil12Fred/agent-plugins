"""Which running Codex client has which session open.

Codex publishes no process <-> session mapping, so they are paired by the answers each client
showed (:mod:`codex_sessions.evidence`) and, when it showed none, by directory and by when each
started.
"""

from __future__ import annotations

import contextlib
import os
import signal
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from codex_sessions import config, evidence
from codex_sessions.transcripts import CodexSession, load_sessions

NAMES = frozenset({"codex", "codex-linux-sandbox"})


def codex_processes() -> list[tuple[int, str, float]]:
    """Return interactive Codex processes as ``(pid, cwd, start_epoch)`` tuples."""
    if not Path("/proc").is_dir():
        return []
    try:
        ticks = os.sysconf("SC_CLK_TCK")
        with Path("/proc/stat").open(encoding="utf-8") as handle:
            boot = next(float(line.split()[1]) for line in handle if line.startswith("btime "))
    except (OSError, StopIteration, ValueError):
        return []

    names = NAMES | {Path(config.current().binary).name}
    found: list[tuple[int, str, float]] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            pid = int(entry.name)
            raw_args = (entry / "cmdline").read_bytes().split(b"\0")
            args = [arg.decode(errors="replace") for arg in raw_args if arg]
            if not args or Path(args[0]).name not in names:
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


CLOCK_TOLERANCE = 5.0
"""A marker may predate its client by this much: the clocks are not the same one."""

Process = tuple[int, str, float]


def process_identity(pid: int) -> str | None:
    """The identity persisted by a worker record, or ``None`` when ``pid`` is gone."""
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return f"{pid}@{boot}:{stat.rsplit(')', 1)[1].split()[19]}"
    except (OSError, IndexError, ValueError):
        return None


def _command_line(pid: int) -> list[str]:
    try:
        return [
            arg.decode(errors="replace")
            for arg in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if arg
        ]
    except OSError:
        return []


def _resumed_sid(pid: int, session_ids: set[str]) -> str | None:
    """The thread named by this client's own ``resume <sid>`` arguments, if any."""
    argv = _command_line(pid)
    for index, arg in enumerate(argv[:-1]):
        if arg == "resume" and argv[index + 1] in session_ids:
            return argv[index + 1]
    return None


def _markers(s: CodexSession) -> list[float]:
    """When a client of this thread is known to have started it or resumed it."""
    epochs: list[float] = []
    if s.started_at:
        with contextlib.suppress(TypeError, ValueError):
            epochs.append(datetime.fromisoformat(s.started_at.replace("Z", "+00:00")).timestamp())
    # ``codex resume --last`` starts a new client long after the thread's original
    # session_meta timestamp. Codex writes a shell snapshot for the resumed thread,
    # whose mtime is the reliable client-start marker in that case.
    for snapshot in config.current().home.glob(f"shell_snapshots/{s.sid}.*.sh"):
        with contextlib.suppress(OSError):
            epochs.append(snapshot.stat().st_mtime)
    return epochs


def interrupt_run(sid: str) -> bool:
    """Interrupt the ``codex exec resume`` that answers in this thread with no terminal, if one
    does: Codex writes the turn down as interrupted. The thread's id is one of its arguments."""
    stopped = False
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            args = entry.read_bytes().decode(errors="replace").split("\0")
            if sid in args and {"exec", "resume"} <= set(args[: args.index(sid)]):
                os.kill(int(entry.parent.name), signal.SIGINT)
                stopped = True
    return stopped


def match_clients(
    sessions: list[CodexSession],
    processes: list[Process],
    records: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, int]:
    """``{session id: pid}`` for the pairs that can only be each other.

    The pid is typed into and killed, so a guess is worse than nothing: a client that could
    be two sessions, or a session that could be two clients, is left out. What a client showed
    settles it; only for one that showed nothing is its start compared. A marker never
    predates its client, which rules out a closed session and the next client opened.
    """
    claims: dict[str, set[int]] = {}
    session_ids = {s.sid for s in sessions}

    def claim(sid: str | None, pid: int) -> None:
        if sid in session_ids:
            claims.setdefault(sid, set()).add(pid)

    recorded_pids: set[int] = set()
    for sid, record in (records or {}).items():
        wanted = str(record.get("proc") or "")
        if wanted:
            for pid, _where, _started in processes:
                if process_identity(pid) == wanted:
                    claim(sid, pid)
                    recorded_pids.add(pid)
    settled: set[int] = set()
    for pid, where, started in processes:
        resumed = _resumed_sid(pid, session_ids)
        claim(resumed, pid)
        if resumed:
            settled.add(pid)
        found_sid, known = evidence.thread_of(pid, where, started, sessions)
        if known:
            settled.add(pid)
        if found_sid:
            claims.setdefault(found_sid, set()).add(pid)
    settled.update(recorded_pids)
    by_pid: dict[int, set[str]] = {}
    for sid, pids in claims.items():
        for pid in pids:
            by_pid.setdefault(pid, set()).add(sid)
    proven = {
        sid: next(iter(pids))
        for sid, pids in claims.items()
        if len(pids) == 1 and by_pid[next(iter(pids))] == {sid}
    }
    by_start = _match_by_start(
        [s for s in sessions if s.sid not in claims],
        [p for p in processes if p[0] not in settled],
    )
    return {**by_start, **proven}


def _match_by_start(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    window = config.current().start_window
    by_session: dict[str, set[int]] = {}
    by_pid: dict[int, set[str]] = {}
    for s in sessions:
        if not s.cwd:
            continue
        cwd, marks = str(Path(s.cwd).resolve()), _markers(s)
        for pid, where, started in processes:
            if where == cwd and any(-CLOCK_TOLERANCE <= m - started <= window for m in marks):
                by_session.setdefault(s.sid, set()).add(pid)
                by_pid.setdefault(pid, set()).add(s.sid)
    return {
        sid: next(iter(pids))
        for sid, pids in by_session.items()
        if len(pids) == 1 and by_pid[next(iter(pids))] == {sid}
    }


def live_pid(session: CodexSession) -> int | None:
    """PID of the interactive Codex client that has this thread open, if any.

    A thread open in a terminal is locked by that client: ``codex exec resume`` on it
    fails with ``thread-store conflict``. The caller must type into the terminal instead.
    """
    return match_clients(load_sessions(), codex_processes()).get(session.sid)
