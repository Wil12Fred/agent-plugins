"""The runtime's ``doctor`` (the session manager's ``worker doctor``): is a tmux worker
linked to another Claude session?

Read-only. Measured 2026-11-28: a worker launched from a shell inside a Claude session (or
into a tmux server first started from one) inherits that session's ``CLAUDECODE`` /
``CLAUDE_*`` variables, and Claude Code then treats it as a child — ``--name`` ignored,
``/rename`` in either renames both. Three places show it, and this reports all three:

* the worker pane's own environment (``/proc/<pid>/environ``; ``unknown`` off Linux or when
  unreadable, which is never counted as tainted — an unmeasured answer is not a "no");
* the tmux server's global environment, which every *later* session inherits;
* ``claude agents --json``: a live name carried by more than one session.

A worker is **tainted** when its environment holds session variables or its name is shared;
a tainted global environment fails the check too, because the next launch inherits it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from terminals import Tmux

from claude_sessions import cleanenv
from claude_sessions.workerspec import ClaudeWorker


def duplicate_names(agents: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Each name carried by more than one live session -> those session ids."""
    by_name: dict[str, list[str]] = {}
    for a in agents:
        if a.get("pid") and a.get("name"):
            by_name.setdefault(str(a["name"]), []).append(str(a.get("sessionId") or "?"))
    return {n: sids for n, sids in sorted(by_name.items()) if len(sids) > 1}


def diagnose(
    specs: Sequence[ClaudeWorker],
    tmux: Tmux,
    agents: list[dict[str, Any]],
    environ_of: Callable[[int], dict[str, str] | None] = cleanenv.proc_environ,
) -> dict[str, Any]:
    """The report for every tmux worker in ``specs``. Reads, never changes."""
    dupes = duplicate_names(agents)
    try:
        global_env = tmux.global_env()
    except OSError:  # no tmux here: nothing is inherited from its server
        global_env = None
    global_vars = cleanenv.session_vars(global_env) if global_env is not None else None
    workers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for spec in specs:
        if spec.terminal != "tmux" or spec.session in seen:
            continue  # several declarations may hand over to one worker: report it once
        name = spec.session
        seen.add(name)
        pid = tmux.pane_pid(name) if tmux.exists(name) else None
        env = environ_of(pid) if pid else None
        found = cleanenv.session_vars(env) if env is not None else None
        why: list[str] = []
        if pid is None:
            why.append("no tmux session")
        if found:
            why.append(f"pane environment has {len(found)} session vars")
        if name in dupes:
            why.append(f"name {name!r} is carried by {len(dupes[name])} live sessions")
        workers.append(
            {
                "session": name,
                "pane_pid": pid,
                "session_vars": len(found) if found is not None else "unknown",
                "session_var_names": found or [],
                "duplicates": dupes.get(name, []),
                "tainted": bool(found) or name in dupes,
                "why": why,
            }
        )
    ok = not any(w["tainted"] for w in workers) and not global_vars
    return {
        "ok": ok,
        "tmux_global": {
            "session_vars": len(global_vars) if global_vars is not None else "no server",
            "session_var_names": global_vars or [],
        },
        "duplicate_names": dupes,
        "workers": workers,
    }
