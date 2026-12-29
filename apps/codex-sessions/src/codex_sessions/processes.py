"""Which Codex process holds which rollout open.

The kernel's read-write rollout descriptors decide open/closed and the PID. Answer evidence is
only used to choose the displayed root when one client holds several root rollouts.
"""

from __future__ import annotations

import contextlib
import os
import signal
from datetime import datetime
from pathlib import Path

from codex_sessions import config, evidence
from codex_sessions.transcripts import UUID_RE, CodexSession, load_sessions

NAMES = frozenset({"codex", "codex-linux-sandbox"})
CLOCK_TOLERANCE = 5.0


def codex_processes() -> list[tuple[int, str, float]]:
    """Return Codex processes that may hold rollout files as ``(pid, cwd, start_epoch)``."""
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
            if any(arg in {"app-server", "app-server-daemon"} for arg in args[1:]):
                continue
            stat = (entry / "stat").read_text(encoding="utf-8")
            start_ticks = int(stat.rsplit(")", 1)[1].split()[19])
            cwd = str((entry / "cwd").resolve())
        except (OSError, ValueError, IndexError):
            continue
        found.append((pid, cwd, boot + start_ticks / ticks))
    return found


Process = tuple[int, str, float]


def _rollouts(pid: int, *, proc_root: Path = Path("/proc")) -> dict[str, float]:
    """Read-write rollout files held by ``pid`` as ``{thread id: newest mtime}``.

    ``/proc/<pid>/fd`` is the authority for open/closed. The access mode comes from fdinfo,
    because a reader such as an editor must not make a closed thread live.
    """
    found: dict[str, float] = {}
    root = config.current().sessions_dir.resolve()
    proc = proc_root / str(pid)
    try:
        descriptors = list((proc / "fd").iterdir())
    except OSError:
        return found
    for descriptor in descriptors:
        try:
            link = Path(os.readlink(descriptor))
            if root not in link.resolve().parents:
                continue
            info = (proc / "fdinfo" / descriptor.name).read_text(encoding="ascii")
            raw = next(
                line.split(":", 1)[1] for line in info.splitlines() if line.startswith("flags:")
            )
            if int(raw, 8) & os.O_ACCMODE != os.O_RDWR:
                continue
            match = UUID_RE.search(link.name)
            if not match:
                continue
            mtime = link.stat().st_mtime_ns
        except (OSError, StopIteration, ValueError):
            # A process may close the descriptor between listing fd and reading fdinfo.
            continue
        found[match.group(1)] = max(found.get(match.group(1), 0), float(mtime))
    return found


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


def _command_line(pid: int) -> list[str]:
    try:
        return [
            arg.decode(errors="replace")
            for arg in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if arg
        ]
    except OSError:
        return []


def terminal_pid(pid: int) -> int | None:
    """Return ``pid`` only when it is a client with a terminal to type into."""
    return None if "exec" in _command_line(pid)[1:] else pid


def daemon_pid(pid: int) -> bool:
    """Whether the process is Codex's shared app-server, not an interactive client."""
    return any(arg in {"app-server", "app-server-daemon"} for arg in _command_line(pid)[1:])


def match_clients(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    """Map only rollout files held read-write by Codex processes to their displayed thread.

    A client can hold several roots after ``/new``. Evidence chooses the displayed one, then the
    newest write does; ties are refused. Subagent rollouts never become the displayed session.
    """
    found = {s.sid: s for s in sessions}
    processes = [p for p in processes if not daemon_pid(p[0])]
    held = {pid: _rollouts(pid) for pid, _where, _started in processes}
    by_sid: dict[str, set[int]] = {}
    for pid, files in held.items():
        for sid in files:
            if sid in found:
                by_sid.setdefault(sid, set()).add(pid)
    matched: dict[str, int] = {}
    for pid, files in held.items():
        roots = [sid for sid in files if sid in found and not found[sid].parent]
        if len(roots) == 1:
            matched[roots[0]] = pid
            continue
        if len(roots) < 2:
            continue
        _pid, where, started = next(p for p in processes if p[0] == pid)
        shown, _known = evidence.thread_of(pid, where, started, sessions)
        if shown in roots:
            matched[shown] = pid
            continue
        newest = max(files[sid] for sid in roots)
        latest = [sid for sid in roots if files[sid] == newest]
        if len(latest) == 1:
            matched[latest[0]] = pid
    certain = {sid: pid for sid, pid in matched.items() if len(by_sid[sid]) == 1}

    # The file is not held by a plain client that delegates to Codex's app-server daemon.  That
    # one exceptional case keeps the old evidence/start matching: it identifies the interactive
    # client, but does not claim that the daemon's descriptor proves liveness.
    fallback_processes = [
        p for p in processes if not held[p[0]] and terminal_pid(p[0]) is not None
    ]
    fallback_sessions = [s for s in sessions if s.sid not in certain]
    fallback = match_without_rollout(fallback_sessions, fallback_processes)
    return {**fallback, **certain}


def match_without_rollout(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    """The narrow exception for interactive clients delegated to the shared app-server."""
    claims: dict[str, set[int]] = {}
    session_ids = {s.sid for s in sessions}
    settled: set[int] = set()
    for pid, where, started in processes:
        shown, known = evidence.thread_of(pid, where, started, sessions)
        if known:
            settled.add(pid)
        if shown in session_ids:
            claims.setdefault(shown, set()).add(pid)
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


def _markers(session: CodexSession) -> list[float]:
    epochs: list[float] = []
    try:
        if session.started_at:
            epochs.append(
                datetime.fromisoformat(session.started_at.replace("Z", "+00:00")).timestamp()
            )
    except (TypeError, ValueError):
        pass
    for snapshot in config.current().home.glob(f"shell_snapshots/{session.sid}.*.sh"):
        with contextlib.suppress(OSError):
            epochs.append(snapshot.stat().st_mtime)
    return epochs


def _match_by_start(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    window = config.current().start_window
    by_session: dict[str, set[int]] = {}
    by_pid: dict[int, set[str]] = {}
    for session in sessions:
        if not session.cwd:
            continue
        cwd, marks = str(Path(session.cwd).resolve()), _markers(session)
        for pid, where, started in processes:
            if where == cwd and any(-CLOCK_TOLERANCE <= mark - started <= window for mark in marks):
                by_session.setdefault(session.sid, set()).add(pid)
                by_pid.setdefault(pid, set()).add(session.sid)
    return {
        sid: next(iter(pids))
        for sid, pids in by_session.items()
        if len(pids) == 1 and by_pid[next(iter(pids))] == {sid}
    }


def live_pid(session: CodexSession) -> int | None:
    """PID of the terminal Codex client that has this thread's rollout open, if any.

    A thread open in a terminal is locked by that client: ``codex exec resume`` on it fails with
    ``thread-store conflict``. The caller must type into the terminal instead.
    """
    pid = held_pid(session)
    return terminal_pid(pid) if pid else None


def held_pid(session: CodexSession) -> int | None:
    """PID of the client mapped to this thread, by rollout or the documented daemon exception."""
    return match_clients(load_sessions(), codex_processes()).get(session.sid)
