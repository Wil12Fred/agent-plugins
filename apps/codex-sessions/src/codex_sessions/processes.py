"""Which Codex process holds which rollout open.

The kernel's read-write rollout descriptors decide open/closed and the PID. Answer evidence is
only used to choose the displayed root when one client holds several root rollouts.
"""

from __future__ import annotations

import contextlib
import os
import signal
from pathlib import Path

from codex_sessions import config, evidence
from codex_sessions.transcripts import UUID_RE, CodexSession, load_sessions

NAMES = frozenset({"codex", "codex-linux-sandbox"})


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


def match_clients(sessions: list[CodexSession], processes: list[Process]) -> dict[str, int]:
    """Map only rollout files held read-write by Codex processes to their displayed thread.

    A client can hold several roots after ``/new``. Evidence chooses the displayed one, then the
    newest write does; ties are refused. Subagent rollouts never become the displayed session.
    """
    found = {s.sid: s for s in sessions}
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
    return {sid: pid for sid, pid in matched.items() if len(by_sid[sid]) == 1}


def live_pid(session: CodexSession) -> int | None:
    """PID of the terminal Codex client that has this thread's rollout open, if any.

    A thread open in a terminal is locked by that client: ``codex exec resume`` on it fails with
    ``thread-store conflict``. The caller must type into the terminal instead.
    """
    pid = held_pid(session)
    return terminal_pid(pid) if pid else None


def held_pid(session: CodexSession) -> int | None:
    """PID of any Codex process holding this thread's rollout, including ``codex exec``."""
    return match_clients(load_sessions(), codex_processes()).get(session.sid)
