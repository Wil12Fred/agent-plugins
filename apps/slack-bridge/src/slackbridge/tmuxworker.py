"""A route's worker as an interactive Claude session in a **detached tmux session**.

The default worker (route ``terminal = "tmux"``): visible on demand —
``tmux attach -t <session>`` — without opening a window or stealing focus, and reachable by
``tmux send-keys``. The tmux session is named after the route's ``session`` key, and the
bridge records the Claude session id it runs in the alerts state file, so it can tell its
own worker from anything else that happens to carry the name.

Measured with Claude Code 2.1.332 and tmux 3.8 (2026-11-25), in a detached session:

* ``tmux new-session -d -s <name> -c <cwd> claude …`` runs claude as the pane's own process
  (``pane_pid`` *is* the claude pid); ``claude agents --json`` lists it as ``interactive``,
  ``idle``, about 1.2 s after the launch;
* a prompt given on the command line is submitted by Claude itself (``busy`` 0.6 s after
  launch), so a (re)launch carries its prompt and does not race the TUI's readiness;
* ``--resume <sid>`` in an interactive launch keeps the **same** session id;
* text sent with ``send-keys`` while claude is mid-turn is queued by Claude Code itself
  (``queue-operation`` enqueue/dequeue in the transcript) and answered after the turn;
* Shift+Tab changes the mode at once in the footer (``⏸ manual mode on``, ``⏵⏵ accept edits
  on``, ``⏸ plan mode on``, ``⏵⏵ auto mode on``, ``⏵⏵ don't ask on``) but the transcript only
  records it with the next prompt — and records ``manual`` as ``"default"``. So the live
  mode is read from the pane's footer, and the transcript is only the fallback.

Decisions, before every hand-over (:func:`plan`):

* no tmux session with the name -> **launch**: ``--resume <recorded sid>`` when one is
  recorded (its conversation continues), else ``--session-id <new uuid>``;
* a tmux session with the name that is not the recorded worker (no record, another session
  id, no claude in it) -> **conflict**: it is not ours, so it is neither typed into nor
  killed;
* ours, in the route's mode -> **inject** (also while busy: Claude queues it);
* ours, in another mode -> **relaunch**: ``tmux kill-session`` and launch with
  ``--resume``; while it is mid-turn it is left to finish (**busy**, the prompt waits in the
  bridge's queue).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from slackbridge import claude, worker
from slackbridge.routes import AlertRoute

FOOTER_MODES = (
    ("don't ask on", "dontAsk"),
    ("accept edits on", "acceptEdits"),
    ("plan mode on", "plan"),
    ("auto mode on", "auto"),
    ("manual mode on", "manual"),
    ("bypass permissions on", "bypassPermissions"),  # not measured: never cycled into
)
"""Footer text of each permission mode, as the TUI prints it."""
TRANSCRIPT_ALIASES = {"default": "manual"}
"""The transcript's name for a mode, where it differs from ``--permission-mode``'s."""
PANE_WIDTH, PANE_HEIGHT = "200", "50"
"""A detached pane is 80x24 by default; wide enough that the footer is never cut."""
TMUX_TIMEOUT = 10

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


def session_vars(environ: Mapping[str, str]) -> list[str]:
    """The session-scoped variable names in ``environ``, sorted. Names only, never values."""
    return sorted(n for n in environ if is_session_var(n))


def clean_environ(environ: Mapping[str, str]) -> dict[str, str]:
    """``environ`` without its session-scoped variables."""
    return {k: v for k, v in environ.items() if not is_session_var(k)}


def unset_prefix(environ: Mapping[str, str]) -> list[str]:
    """``env -u VAR …`` for every known session variable and any other one in ``environ``.

    ``env`` execs the command, so the pane's process is still claude itself (``pane_pid`` is
    the claude pid, which :func:`plan` relies on). ``-u`` of an unset variable is a no-op.
    """
    names = sorted(set(SESSION_VARS) | set(session_vars(environ)))
    return ["env", *[arg for n in names for arg in ("-u", n)]]


def parse_tmux_env(text: str) -> dict[str, str]:
    """``tmux show-environment`` output as a dict; ``-VAR`` (marked removed) lines are skipped."""
    env: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("-") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key] = value
    return env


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


def available() -> bool:
    return shutil.which("tmux") is not None


# Targets: `=name` is an exact session match (a bare name is a prefix match, so
# "worker" would hit "worker-2"). Pane commands need `=name:` — measured: `capture-pane -t
# =name` answers "can't find pane: =name", which read as "no footer" and hid a Shift+Tab.
def _tmux(*args: str) -> subprocess.CompletedProcess[str]:
    return _exec(["tmux", *args])


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return _exec(argv)


def _exec(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ``argv`` with the session variables removed from its environment.

    If this call is the one that starts the tmux server, the server's global environment —
    which every later ``new-session`` inherits, whoever runs it — is built from this one.
    """
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=TMUX_TIMEOUT,
        check=False,
        env=clean_environ(os.environ),
    )


def _no_server(stderr: str) -> bool:
    return "no server running" in stderr or "error connecting to" in stderr


@dataclass
class Tmux:
    """The four tmux operations the worker needs; replaced by a fake in tests."""

    def exists(self, name: str) -> bool:
        return _tmux("has-session", "-t", f"={name}").returncode == 0

    def pane_pid(self, name: str) -> int | None:
        out = _tmux("list-panes", "-t", f"={name}:", "-F", "#{pane_pid}").stdout.split()
        return int(out[0]) if out and out[0].isdigit() else None

    def capture(self, name: str) -> str:
        return _tmux("capture-pane", "-p", "-t", f"={name}:").stdout

    def kill(self, name: str) -> bool:
        return _tmux("kill-session", "-t", f"={name}").returncode == 0

    def global_env(self) -> dict[str, str] | None:
        """The tmux server's global environment; ``None`` when no server is running."""
        listed = _tmux("show-environment", "-g")
        return parse_tmux_env(listed.stdout) if listed.returncode == 0 else None

    def scrub_global_env(self) -> tuple[list[str], str]:
        """Remove the session variables from the server's global environment.

        Returns ``(removed names, error)``; an error never raises — a launch must not be
        blocked by it, and the caller reports it. No server running is not an error: there
        is nothing for a new session to inherit, and the server this launch starts is built
        from :func:`_exec`'s clean environment.
        """
        listed = _tmux("show-environment", "-g")
        if listed.returncode != 0:
            err = (listed.stderr or "").strip()
            return [], "" if _no_server(err) else f"show-environment -g: {err or 'failed'}"
        removed: list[str] = []
        failed: list[str] = []
        for var in session_vars(parse_tmux_env(listed.stdout)):
            done = _tmux("set-environment", "-gu", var).returncode == 0
            (removed if done else failed).append(var)
        return removed, f"set-environment -gu failed for {failed}" if failed else ""

    def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        self.scrub_global_env()  # best effort here; `worker restart` reports its outcome
        full = launch_argv(name, cwd, argv, scoped=_under_systemd(), environ=os.environ)
        # Both paths go through a module-level runner the tests replace, so no unit test can
        # ever start a real tmux or claude.
        result = _tmux(*full[1:]) if full[0] == "tmux" else _run(full)
        return result.returncode == 0, (result.stderr or result.stdout).strip()


def _under_systemd() -> bool:
    """True when the bridge runs as a systemd unit (``INVOCATION_ID``) and can make a scope."""
    return bool(os.environ.get("INVOCATION_ID")) and shutil.which("systemd-run") is not None


def launch_argv(
    name: str,
    cwd: str,
    argv: list[str],
    *,
    scoped: bool,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """The command that starts the detached worker session.

    The worker command runs under :func:`unset_prefix`, so a launch from a shell inside a
    Claude session (or into a tmux server first started from one) does not make the worker
    a child of that session. ``environ`` defaults to the process environment, read at call
    time.

    Measured: the bridge's unit has ``KillMode=control-group``, so a tmux server it spawns
    lives in its cgroup and every restart of the bridge killed the worker with it. Under
    systemd the launch goes through its own transient scope (``systemd-run --user
    --scope``), which outlives the unit. If a tmux server is already running elsewhere,
    ``new-session`` simply joins it and the scope holds only the short-lived client.
    """
    tmux = ["tmux", "new-session", "-d", "-s", name, "-x", PANE_WIDTH, "-y", PANE_HEIGHT]
    env = os.environ if environ is None else environ
    tmux += ["-c", cwd, *unset_prefix(env), *argv]
    if not scoped:
        return tmux
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", *tmux]


def footer_mode(pane: str) -> str | None:
    """The mode the pane's footer shows, from its last matching line; ``None`` if none."""
    for line in reversed(pane.splitlines()):
        text = line.replace("’", "'")
        for marker, mode in FOOTER_MODES:
            if marker in text:
                return mode
    return None


def normalise(mode: str | None) -> str | None:
    return TRANSCRIPT_ALIASES.get(mode, mode) if mode else None


@dataclass(frozen=True)
class Plan:
    action: str
    """``launch`` | ``inject`` | ``relaunch`` | ``busy`` | ``conflict``."""
    reason: str
    pid: int | None = None
    resume: str | None = None
    """Recorded session id to ``--resume``; ``None`` = a fresh ``--session-id``."""
    namesakes: tuple[int, ...] = ()


def plan(
    route: AlertRoute,
    agents: list[dict[str, Any]],
    *,
    recorded: str | None,
    just_launched: bool = False,
    tmux: Tmux | None = None,
    transcript_mode: Callable[[worker.Worker], str | None] | None = None,
) -> Plan:
    """Decide how a prompt reaches the tmux worker of ``route``. Reads, never changes."""
    ops = tmux or Tmux()
    name = route.session
    if not ops.exists(name):
        if just_launched:
            return Plan("busy", "launched moments ago and not listed yet")
        why = f"no tmux session {name!r}" + (f": resuming {recorded}" if recorded else "")
        return Plan("launch", why, resume=recorded)
    pid = ops.pane_pid(name)
    agent = next((a for a in agents if pid and a.get("pid") == pid), None)
    sid = str((agent or {}).get("sessionId") or "")
    namesakes = tuple(
        int(a["pid"])
        for a in agents
        if a.get("name") == name and a.get("pid") and a.get("pid") != pid
    )
    if agent is None:
        if just_launched:
            return Plan("busy", "launched moments ago and not listed yet", pid)
        return Plan("conflict", f"tmux session {name!r} runs no Claude session (pane pid {pid})")
    if not recorded or sid != recorded:
        return Plan(
            "conflict",
            f"tmux session {name!r} runs session {sid or '?'}, not the recorded worker "
            f"{recorded or '(none recorded)'}: not ours, left alone",
            pid,
        )
    live = footer_mode(ops.capture(name))
    if live is None:
        cwd = str(agent.get("cwd") or route.cwd)
        w = worker.Worker(id=sid[:8], session_id=sid, cwd=cwd, alive=True, busy=False, state="")
        live = normalise((transcript_mode or (lambda x: worker.last_mode(worker.transcript(x))))(w))
    busy = agent.get("status") == "busy"
    if live != route.permission_mode:
        if busy:
            return Plan("busy", f"mode {live} != {route.permission_mode}, mid-turn", pid)
        return Plan(
            "relaunch",
            f"mode {live or 'unknown'} != {route.permission_mode}",
            pid,
            resume=recorded,
            namesakes=namesakes,
        )
    return Plan(
        "inject", f"live in mode {live}" + (", busy" if busy else ""), pid, namesakes=namesakes
    )


def command(
    route: AlertRoute,
    *,
    resume: str | None,
    prompt: str | None,
    has_transcript: Callable[[str], bool] | None = None,
) -> tuple[list[str], str]:
    """``(argv, session id)`` of the interactive claude a (re)launch runs.

    ``--resume`` only when the recorded session has a transcript on disk. Measured: a worker
    launched without a prompt and stopped before its first turn leaves no conversation, and
    ``claude --resume`` of it exits at once — the tmux session closes with it. Such a session
    is started fresh under the same id instead.
    """
    sid = resume or str(uuid.uuid4())
    exists = has_transcript or (lambda s: claude.find_session(s) is not None)
    argv = [claude.CLAUDE_BIN, *route.launch_flags()]
    argv += ["--resume", sid] if resume and exists(sid) else ["--session-id", sid]
    if prompt:
        argv.append(prompt)
    return argv, sid
