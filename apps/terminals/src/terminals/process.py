"""The process tree around a pid: who hosts it, and how to end it."""

from __future__ import annotations

import os
import signal
import time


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
        return True, f"pid {pid} ya no existía"
    except PermissionError:
        return False, f"sin permiso para terminar pid {pid}"
    for _ in range(20):  # up to ~2s for a graceful exit
        time.sleep(0.1)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True, f"pid {pid} terminado (SIGTERM)"
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True, f"pid {pid} terminado"
    return True, f"pid {pid} forzado (SIGKILL)"
