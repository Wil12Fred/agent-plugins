"""Keeping a worker from inheriting the Claude session that launched it."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from opscore.env import env_file_names
from terminals import Tmux

from claude_sessions import backend

SESSION_VARS = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_BRIDGE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_CHILD_NOTES_DIR",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_HOST_SHORT_TEMP_DIRS",
    "CLAUDE_EFFORT",
    "CLAUDE_JOB_DIR",
    "CLAUDE_PID",
)
"""Variables a running Claude Code session exports to every process it starts.

Measured 2026-11-28: a worker launched from a shell inside a Claude session inherits these,
and Claude Code then treats it as a **child** of that session — ``--name`` is ignored and
``/rename`` in either one renames both. They are always neutralised at launch, present or
not, because the pane's environment does not come from the launcher: it comes from the tmux
server's *global* environment, which keeps whatever the shell that first started the server
had. The list is what was measured; :func:`is_session_var` widens it to the whole family."""

KEEP_VARS = frozenset(
    {
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH",
        "CLAUDE_CODE_SKIP_VERTEX_AUTH",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
        "CLAUDE_CODE_API_KEY_HELPER_TTL_MS",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "CLAUDE_CODE_DISABLE_TERMINAL_TITLE",
        "CLAUDE_CODE_SHELL_PREFIX",
        "CLAUDE_CODE_SUBAGENT_MODEL",
        "CLAUDE_CODE_OAUTH_TOKEN",
    }
)
"""User-level configuration that shares the ``CLAUDE_`` prefix and must reach the worker.

The choice is deny-by-default: every ``CLAUDECODE``/``CLAUDE_*`` variable is treated as
session-scoped **except** these. A session variable Claude Code adds tomorrow is then
stripped without anyone updating a list — and the failure it would otherwise cause is the
silent one (a worker linked to whoever launched it). The opposite mistake, a new user-level
setting being stripped, is loud: the worker visibly ignores it, and the fix is one line here."""


def is_session_var(name: str) -> bool:
    """True for a variable that ties a process to the Claude session that started it."""
    if name in KEEP_VARS:
        return False
    return name == "CLAUDECODE" or name.startswith("CLAUDE_")


def private_test() -> Callable[[str], bool]:
    """Whether a variable must not reach a session started from here: the launching session's,
    and every name of the project's `.env` (measured 2026-12-13: a worker that answers people in
    chat was started with all 68 of them, passwords included). What the session needs from that
    file its own commands load, or :data:`FORWARD_VARS` and the backend give it."""
    from_file = env_file_names() - set(FORWARD_VARS) - KEEP_VARS
    return lambda name: is_session_var(name) or name in from_file


def session_vars(environ: Mapping[str, str]) -> list[str]:
    """The session-scoped variable names in ``environ``, sorted. Names only, never values."""
    return sorted(n for n in environ if is_session_var(n))


def clean_environ(environ: Mapping[str, str]) -> dict[str, str]:
    """``environ`` without its session-scoped variables nor the `.env`'s."""
    private = private_test()
    return {k: v for k, v in environ.items() if not private(k)}


def proc_environ(pid: int, proc: Path = Path("/proc")) -> dict[str, str] | None:
    """The environment of ``pid`` from ``/proc/<pid>/environ``; ``None`` where unreadable
    (not Linux, another user's process, the process is gone)."""
    try:
        raw = (proc / str(pid) / "environ").read_bytes()
    except OSError:
        return None
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        key, sep, value = item.partition(b"=")
        if sep:
            env[key.decode(errors="replace")] = value.decode(errors="replace")
    return env


FORWARD_VARS = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
    "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
)
"""Explicit provider/context variables that a new tmux session must receive."""


def forwarded_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return explicit provider/context variables for a newly created tmux session."""
    values = os.environ if environ is None else environ
    return {key: values[key] for key in FORWARD_VARS if key in values}


def worker_tmux(extra_environment: Mapping[str, str] | None = None) -> Tmux:
    """tmux for workers: backend and explicit variables in, session and `.env` variables out."""
    extra = dict(extra_environment or {})

    def environment() -> Mapping[str, str]:
        values = backend.worker_environment()
        values.update(extra)
        return values

    return Tmux(
        environment=environment,
        private=private_test(),
        always_private=SESSION_VARS,
    )
