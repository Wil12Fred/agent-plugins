"""A route's worker as an interactive Claude session in a **detached tmux session**.

The default worker (route ``terminal = "tmux"``): visible on demand —
``tmux attach -t <session>`` — without opening a window or stealing focus, and reachable by
``tmux send-keys``. The tmux session is named after the route's ``session`` key, and the
supervisor records the Claude session id it runs, so it can tell its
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
  caller's queue).
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from terminals import Tmux

from claude_sessions import backend, live, worker
from claude_sessions import sessions as claude
from claude_sessions.spec import WorkerSpec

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


RULE = re.compile(r"^\s*─{3,}.*$")
"""The line above and below the input box."""
MODE_GLYPHS = ("⏵⏵", "⏸")


def process_agent(pid: int) -> tuple[str | None, str | None] | None:
    """The ``--agent`` and ``--agents`` the live process was started with; ``None`` when its
    command line cannot be read."""
    args = process_args(pid)
    if args is None:
        return None

    def value(flag: str) -> str | None:
        if flag not in args:
            return None
        index = args.index(flag)
        return args[index + 1] if index + 1 < len(args) else None

    return value("--agent"), value("--agents")


@dataclass(frozen=True)
class Screen:
    """The bottom of a pane: what its input box holds and what is under it."""

    box: tuple[str, ...]
    footer: tuple[str, ...]


def screen(pane: str) -> Screen | None:
    """The input box is what the last two rules enclose; ``None`` when there are not two."""
    lines = [line.rstrip() for line in pane.splitlines() if line.strip()]
    rules = [i for i, line in enumerate(lines) if RULE.match(line)]
    if len(rules) < 2:
        return None
    above, below = rules[-2:]
    return Screen(tuple(lines[above + 1 : below]), tuple(lines[below + 1 :]))


def _mode_footer(lines: tuple[str, ...]) -> bool:
    """The footer of a conversation. The agents view has the same glyph and no ``on``."""
    return any(
        line.lstrip().startswith(MODE_GLYPHS) and footer_mode(line) is not None for line in lines
    )


def shows_agents_view(pane: str) -> bool:
    """True when the pane is the agents view, judged by its structure and not by its words.

    Captured on 2.1.335: the input box holds exactly the placeholder and the line under it is
    ``⏵⏵ don't ask · enter to return · …``; a conversation's is ``⏵⏵ don't ask on (shift+tab to
    cycle) …``. The phrase alone proves nothing: somebody may write it, or it may be suggested
    in the box of a healthy worker. Only a conversation's own footer says "not the view": when
    in doubt nothing is typed, and the prompt waits.
    """
    found = screen(pane)
    if found is None:  # no input box to be seen: the end of the pane is all there is
        end = tuple(line.rstrip() for line in pane.splitlines() if line.strip())[-4:]
        found = Screen(end[:1] if len(end) == 1 else end[-2:-1], end)
    if _mode_footer(found.footer):
        return False
    box = " ".join(line.strip() for line in found.box).removeprefix("❯").strip()
    return box == AGENTS_VIEW or any(VIEW_FOOTER in line for line in found.footer)


def footer_mode(pane: str) -> str | None:
    """The mode the pane's footer shows, from its last matching line; ``None`` if none.

    Only what is under the input box counts when there is one: a conversation may well say
    "plan mode on".
    """
    found = screen(pane)
    for line in reversed(pane.splitlines() if found is None else found.footer):
        text = line.replace("’", "'")
        for marker, mode in FOOTER_MODES:
            if marker in text:
                return mode
    return None


def normalise(mode: str | None) -> str | None:
    return TRANSCRIPT_ALIASES.get(mode, mode) if mode else None


def process_args(pid: int) -> list[str] | None:
    """The live Claude process command line, or ``None`` when it cannot be read."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            raw = handle.read().split(b"\0")
    except OSError:
        return None
    return [part.decode(errors="replace") for part in raw if part]


def process_plugin_dirs(pid: int) -> tuple[Path, ...] | None:
    """The ``--plugin-dir`` values the live process was started with."""
    args = process_args(pid)
    return None if args is None else worker.plugin_dirs_in(args)


def process_model(pid: int) -> str | None:
    """Read the model flag from the live Claude process command line."""
    args = process_args(pid)
    if args is None:
        return None
    try:
        index = args.index("--model")
    except ValueError:
        return None
    return args[index + 1] if index + 1 < len(args) else None


@dataclass(frozen=True)
class Plan:
    action: str
    """``launch`` | ``inject`` | ``relaunch`` | ``busy`` | ``conflict``."""
    reason: str
    pid: int | None = None
    resume: str | None = None
    """Recorded session id to ``--resume``; ``None`` = a fresh ``--session-id``."""
    namesakes: tuple[int, ...] = ()
    dead: bool = False
    """Nothing runs the worker's conversation: relaunch it at once, not at the next alert."""
    needs: str = ""
    """What only a person can do before this worker can be used: ``dialog`` | ``view``."""
    session: str | None = None
    """The live session id when it differs from the recorded one (a ``continued-in``
    successor, or ours after ``/clear``, that was adopted); the caller records it."""
    proc: str | None = None
    """The pane's own process, once verified to be the worker (:func:`process_id`)."""


AGENTS_VIEW = "describe a task for a new session"
"""The agents view's input: text typed there starts a NEW session instead of reaching ours."""
VIEW_FOOTER = "enter to return"
WAITING = live.WAITING
"""``status`` of a session with a dialog or menu open."""
CHAIN_LIMIT = 8
"""Most ``continued-in`` hops followed from the recorded session."""


def continued_in(sid: str) -> str | None:
    """The id the transcript of ``sid`` says it continued in (its last ``continued-in``).

    Measured with Claude Code 2.1.33x (2026-12-01): an interactive session can move to a new
    id while the same TUI keeps running in the pane. The old transcript gets a
    ``{"type": "continued-in", "continuedInSessionId": …}`` record, and ``claude agents``
    then lists the session under a daemon ``bg-spare`` pid (``kind: background``, name
    ``<name> (N)``) whose ``id`` is the prefix of that ``continuedInSessionId``. Neither the
    pid nor the session id equals what the supervisor recorded, but it is the same worker.
    """
    path = claude.find_session(sid)
    if path is None:
        return None
    last: str | None = None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"continued-in"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("type") == "continued-in" and record.get("continuedInSessionId"):
                    last = str(record["continuedInSessionId"])
    except OSError:
        return None
    return last


def continuation(recorded: str, follow: Callable[[str], str | None] | None = None) -> list[str]:
    """``recorded`` followed by every id it continued in, oldest first (cycle-safe)."""
    step = follow or continued_in
    ids = [recorded]
    while len(ids) < CHAIN_LIMIT:
        nxt = step(ids[-1])
        if not nxt or nxt in ids:
            break
        ids.append(nxt)
    return ids


def _is_session(agent: dict[str, Any], sid: str) -> bool:
    if agent.get("sessionId") == sid:
        return True
    short = str(agent.get("id") or "")
    return len(short) >= 8 and sid.startswith(short)


def _named(agent: dict[str, Any], name: str) -> bool:
    """Its name, or its name with the ``(N)`` suffix Claude Code adds to a duplicate."""
    label = str(agent.get("name") or "")
    return label == name or re.fullmatch(rf"{re.escape(name)} \(\d+\)", label) is not None


def _same_dir(agent: dict[str, Any], cwd: Any) -> bool:
    try:
        return os.path.realpath(str(agent.get("cwd") or "")) == os.path.realpath(str(cwd))
    except (TypeError, ValueError):
        return False


def _argv(pid: int) -> list[str]:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            return [part.decode(errors="replace") for part in handle.read().split(b"\0") if part]
    except OSError:
        return []


def process_id(pid: int | None) -> str | None:
    """Which process ``pid`` is now: ``pid@boot:start``, so a reused pid is another one."""
    if not pid:
        return None
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return f"{pid}@{boot}:{stat.rsplit(')', 1)[1].split()[19]}"
    except (OSError, IndexError):
        return None


def launched_for(route: WorkerSpec, pid: int) -> bool:
    """True when ``pid`` was started with this route's ``--name`` (and ``--settings``)."""
    argv = _argv(pid)
    wanted = [("--name", route.session)]
    if route.settings:
        wanted.append(("--settings", str(route.settings)))
    return all(pair in zip(argv, argv[1:], strict=False) for pair in wanted)


def parked_job(route: WorkerSpec, pid: int) -> str | None:
    """The background job our own pane is parked on, if it is.

    Opening the agents view (the ``←`` key) moves the conversation to a job and leaves its TUI
    parked in the pane, with ``parkedJobId`` in its state file (measured, 2.1.335).
    Only a pane launched for this route counts.
    """
    data = claude.session_file(pid) or {}
    job = str(data.get("parkedJobId") or "")
    if not job or not _named(data, route.session) or not _same_dir(data, route.cwd):
        return None
    return job if launched_for(route, pid) else None


def waiting(pid: int, sid: str, agents: list[dict[str, Any]]) -> str | None:
    """What the open dialog of the worker in pane ``pid`` waits for, if one is open.

    Read in Claude Code 2.1.335: ``~/.claude/sessions/<pid>.json`` (and ``claude agents``)
    carries ``status: "waiting"`` plus ``waitingFor`` while a permission prompt, a question or
    a menu is on screen. Text typed then answers *the dialog* — an Enter may approve it. A
    parked pane's own file stays as it was when it was parked, so there it is the job's file
    that counts.
    """
    files = claude.session_files()
    pane = next((d for d in files if d["pid"] == pid), {})
    job = pane.get("parkedJobId")

    def ours(entry: dict[str, Any]) -> bool:
        if entry.get("pid") == pid:
            return not job
        return bool(sid and entry.get("sessionId") == sid) or bool(
            job and entry.get("jobId") == job
        )

    for entry in (*files, *agents):
        if ours(entry) and entry.get("status") == WAITING:
            return str(entry.get("waitingFor") or WAITING)
    return None


def plan(
    route: WorkerSpec,
    agents: list[dict[str, Any]],
    *,
    recorded: str | None,
    proc: str | None = None,
    just_launched: bool = False,
    tmux: Tmux | None = None,
    transcript_mode: Callable[[worker.Worker], str | None] | None = None,
) -> Plan:
    """Decide how a prompt reaches the tmux worker of ``route``. Reads, never changes."""
    ops = tmux or Tmux()
    name = route.session
    selected = backend.current()
    if not backend.available(selected):
        return Plan(
            "conflict",
            f"backend {selected.name!r} is unavailable for model {selected.model!r}",
        )
    if not ops.exists(name):
        if just_launched:
            return Plan("busy", "launched moments ago and not listed yet")
        why = f"no tmux session {name!r}" + (f": resuming {recorded}" if recorded else "")
        return Plan("launch", why, resume=recorded)
    if shows_agents_view(ops.capture(name)):
        # Whatever else is known about the pane: typing here starts a new session, and
        # relaunching kills the view the operator is looking at. It passes, so the prompt waits.
        return Plan(
            "busy",
            f"tmux session {name!r} shows the agents view: nothing is typed into it",
            ops.pane_pid(name),
            needs="view",
        )
    pid = ops.pane_pid(name)
    agent = next((a for a in agents if pid and a.get("pid") == pid), None)
    sid = str((agent or {}).get("sessionId") or "")
    adopted: str | None = None
    if recorded and (agent is None or sid != recorded):
        # The same worker may have moved to a new session id (``continued-in``) and, with
        # it, to a daemon pid outside the pane. Adopt it only when the recorded session's
        # own transcript names it, and it carries our name and directory.
        chain = continuation(recorded)
        successor = next(
            (
                a
                for a in agents
                if _named(a, name)
                and _same_dir(a, route.cwd)
                and any(_is_session(a, c) for c in chain)
            ),
            None,
        )
        if agent is None and successor is not None:
            agent = successor
            sid = str(agent.get("sessionId") or "")
        if agent is not None and any(_is_session(agent, c) for c in chain[1:]):
            sid = str(agent.get("sessionId") or "")
            adopted = sid or None
            recorded = sid or recorded
    in_pane = agent is not None and agent.get("pid") == pid
    if in_pane and recorded and sid and sid != recorded and proc and proc == process_id(pid):
        # ``/clear`` (or ``/resume``) in our own pane: another session id, the very process the
        # supervisor launched. The conversation changed; the worker did not.
        adopted = recorded = sid
    if agent is None and pid:
        job = parked_job(route, pid)
        if job:
            live = [
                a
                for a in agents
                if a.get("id") == job and _named(a, name) and _same_dir(a, route.cwd)
            ]
            if not live and not just_launched:
                return Plan(
                    "relaunch",
                    f"the pane is parked on job {job}, which is not running",
                    pid,
                    resume=recorded,
                    dead=True,
                )
            if live:
                agent = live[0]
                sid = str(agent.get("sessionId") or "")
                adopted = sid if sid != recorded else None
                recorded = sid or recorded
    agent_pid = (agent or {}).get("pid")
    namesakes = tuple(
        int(a["pid"])
        for a in agents
        if a.get("name") == name and a.get("pid") and a.get("pid") not in (pid, agent_pid)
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
    verified = process_id(pid) if in_pane else None
    live_mode = footer_mode(ops.capture(name))
    if live_mode is None:
        cwd = str(agent.get("cwd") or route.cwd)
        w = worker.Worker(id=sid[:8], session_id=sid, cwd=cwd, alive=True, busy=False, state="")
        live_mode = normalise(
            (transcript_mode or (lambda x: worker.last_mode(worker.transcript(x))))(w)
        )
    busy = agent.get("status") == "busy"
    expected_model = route.launch_options().get("--model")
    actual_model = process_model(pid) if pid else None
    if actual_model != expected_model:
        if busy:
            return Plan(
                "busy", "backend/model differs, mid-turn", pid, session=adopted, proc=verified
            )
        return Plan(
            "relaunch",
            f"model {actual_model or 'default'} != {expected_model or 'default'}",
            pid,
            resume=recorded,
            namesakes=namesakes,
            session=adopted,
            proc=verified,
        )
    actual_plugins = process_plugin_dirs(pid) if pid else None
    if actual_plugins is not None and actual_plugins != worker.normalised(route.plugin_dirs):
        if busy:
            return Plan(
                "busy", "plugin directories differ, mid-turn", pid, session=adopted, proc=verified
            )
        return Plan(
            "relaunch",
            f"--plugin-dir {[str(p) for p in actual_plugins]} != "
            f"{[str(p) for p in route.plugin_dirs]}",
            pid,
            resume=recorded,
            namesakes=namesakes,
            session=adopted,
            proc=verified,
        )
    actual_agent = process_agent(pid) if pid else None
    options = route.launch_options()
    wanted_agent = (options.get("--agent"), options.get("--agents"))
    if actual_agent is not None and actual_agent != wanted_agent:
        if busy:
            return Plan(
                "busy", "agent profile differs, mid-turn", pid, session=adopted, proc=verified
            )
        return Plan(
            "relaunch",
            f"agent {actual_agent[0] or 'none'} != {wanted_agent[0] or 'none'}"
            + (" (profile changed)" if actual_agent[0] == wanted_agent[0] else ""),
            pid,
            resume=recorded,
            namesakes=namesakes,
            session=adopted,
            proc=verified,
        )
    if live_mode != route.permission_mode:
        if busy:
            return Plan(
                "busy",
                f"mode {live_mode} != {route.permission_mode}, mid-turn",
                pid,
                session=adopted,
                proc=verified,
            )
        return Plan(
            "relaunch",
            f"mode {live_mode or 'unknown'} != {route.permission_mode}",
            pid,
            resume=recorded,
            namesakes=namesakes,
            session=adopted,
            proc=verified,
        )
    reason = f"live in mode {live_mode}" + (", busy" if busy else "")
    if adopted:
        reason += f", continued in session {adopted}"
    return Plan("inject", reason, pid, namesakes=namesakes, session=adopted, proc=verified)


def command(
    route: WorkerSpec,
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
