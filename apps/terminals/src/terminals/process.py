"""The process tree around a pid: who hosts it, and how to end it."""

from __future__ import annotations

import os
import signal
import time

from opscore.said import said


def ancestors(pid: int) -> list[int]:
    """``pid`` and its ancestors, walked through ``/proc/<pid>/stat``."""
    chain, current = [pid], pid
    for _ in range(25):
        try:
            with open(f"/proc/{current}/stat") as handle:
                ppid = int(handle.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
        if ppid <= 1:
            break
        chain.append(ppid)
        current = ppid
    return chain


def comm(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/comm") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def terminate(pid: int) -> tuple[bool, str]:
    """End a process (SIGTERM, then SIGKILL). Its terminal tab stays open."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True, said("pid {pid} no longer existed", "terminals.gone", pid=pid)
    except PermissionError:
        return False, said("no permission to end pid {pid}", "terminals.no_permission", pid=pid)
    for _ in range(20):  # up to ~2s for a graceful exit
        time.sleep(0.1)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True, said("pid {pid} ended (SIGTERM)", "terminals.ended", pid=pid)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True, said("pid {pid} ended", "terminals.ended_before_kill", pid=pid)
    return True, said("pid {pid} killed (SIGKILL)", "terminals.killed", pid=pid)
