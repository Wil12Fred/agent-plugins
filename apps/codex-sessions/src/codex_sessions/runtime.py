"""The Codex worker runtime: deliver to, ensure, inspect, restart a named worker.

Plugged in by an entry point, whose port it satisfies structurally; nothing here knows who
calls it. The worker is an interactive ``codex`` in a detached tmux session named after it.

``record`` is ``{"sid": …, "tmux": …, "proc": …}``: the caller persists it per worker name and
hands it back. ``sid`` is the Codex thread, kept so a worker that died is resumed on the same
conversation; ``proc`` is which process holds it (a reused pid is another process).

What was measured (0.174.0) and is relied on here:

* a fresh ``codex`` writes no transcript until its first message, so its thread is adopted once
  the transcript appears; :mod:`codex_sessions.processes` pairs it with the pane's process;
* for ~0.3s after the launch the pane runs Codex's ``node`` launcher, which then execs Codex;
* the composer is a ``›`` line between two rules of ``─``. Past prompts and the session picker
  (what ``codex resume`` shows when it cannot open the thread) also start with ``›``: only the
  framed line is the composer;
* while a turn runs the screen says ``esc to interrupt``; a turn cut short by a kill stays open
  in the transcript forever, so the transcript only counts when this process wrote it.

A prompt is never put on the command line: it is typed once the composer is there, as into a
worker that was already running. A launch is not a delivery until it has been typed.

One hand-over at a time per worker is the caller's job.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from opscore.errors import BridgeError, ConfigError
from opscore.said import Said, said
from terminals import Tmux

from codex_sessions import (
    appserver,
    config,
    drive,
    messages,
    processes,
    saved,
    structured,
    transcripts,
    workerspec,
)
from codex_sessions.state import thread_metadata
from codex_sessions.workerspec import APP_SERVER, HEADLESS_SANDBOX, CodexWorker

Record = Mapping[str, Any]
Emit = Callable[[str, Mapping[str, Any]], None]
HEADLESS_ONLY = "a headless worker answers keyed messages only, one `codex exec` each"

PRIVATE_VARS = ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")
"""What Codex exports to the commands it runs. A worker launched from such a command must not
start out believing it is inside another session's sandbox."""
WORKING_LINE = re.compile(r"^\s*•\s*Working \(.*esc to interrupt")
"""Codex's status line while a turn runs (0.174.0)."""
RESUMING_LINE = re.compile(r"^\s*Resuming session")
"""What Codex shows, composer and all, while it opens a thread it may yet fail to open
(measured: an unknown id is drawn ready, then quits with "No saved session found")."""
RULE = "─"
RESUME_TRIES = 2
"""Launches in a row that may fail resuming one thread before it is dropped: Codex can refuse a
thread whose transcript is there (corrupt, from another version), and it would be retried, and
fail, at every prompt."""
THREAD_WAIT = 5.0
"""Seconds to wait, after typing a worker's first prompt, for its new thread to be known."""
STARTUP_CHECK = "Internal startup check. Do not perform any external action. Reply exactly READY."
RENAME_PREFIX = "/rename "


@dataclass(frozen=True)
class Answer:
    """One keyed message's answer: the port's own shape, field for field."""

    record: Record | None = None
    output: Any = None
    session_id: str = ""
    resumed: bool = False
    error: str = ""
    message: str = ""
    retryable: bool = False
    text: str = ""
    stop_reason: str = ""


@dataclass(frozen=True)
class Outcome:
    """What happened, or would: the port's own shape, field for field."""

    action: str
    """inject | launch | relaunch | busy | conflict | error | idle"""
    reason: str = ""
    record: Record | None = None
    """Store this when not None."""
    launched: bool = False
    """Start the "recently launched" grace."""
    warnings: tuple[str, ...] = ()
    advice: str = ""
    steps: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.action not in ("conflict", "error")

    @property
    def delivered(self) -> bool:
        return self.ok and self.action not in ("busy", "idle")


# --- seams (tests replace them) ----------------------------------------------
def tmux_ops() -> Tmux:
    """The tmux operations in use."""
    # Always passed: a tmux server started elsewhere may carry another CODEX_HOME, and a worker
    # writing there would be invisible here (no thread adopted, nothing to resume).
    given = {"CODEX_HOME": str(config.current().home)}
    return Tmux(
        environment=lambda: given,
        private=structured.private_test(),
        always_private=PRIVATE_VARS,
    )


def clients() -> dict[str, int]:
    """``{thread id: pid}`` of every interactive Codex that can only be that thread's."""
    return processes.match_clients(transcripts.load_sessions(), processes.codex_processes())


def command_line(pid: int) -> list[str]:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [arg.decode(errors="replace") for arg in raw.split(b"\0") if arg]


def children(pid: int) -> list[int]:
    try:
        text = Path(f"/proc/{pid}/task/{pid}/children").read_text(encoding="ascii")
    except OSError:
        return []
    return [int(p) for p in text.split() if p.isdigit()]


def started_at(pid: int) -> float | None:
    """When ``pid`` started (epoch seconds)."""
    try:
        with Path("/proc/stat").open(encoding="utf-8") as handle:
            boot = next(float(line.split()[1]) for line in handle if line.startswith("btime "))
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return boot + int(stat.rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, StopIteration, ValueError, IndexError):
        return None


def open_turn(sid: str, since: float | None) -> str:
    """Whether ``sid`` has a turn that has not ended: ``""`` none, ``"mine"`` one the running
    process wrote (at or after ``since``), ``"unsure"`` one it cannot be told whose.

    Measured: a turn cut short by a kill stays open in the transcript, also after the thread
    is resumed. Counted as running, it made the worker busy for good; ignored when its owner is
    not known, a prompt could be typed into a running turn. ``"unsure"`` is neither: nothing is
    typed, and a restart clears it.
    """
    path = transcripts.transcript_of(sid)
    found = transcripts.turn(path, "") if path else None
    if not found or not found.running:
        return ""
    try:
        when = datetime.fromisoformat(found.at.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return "unsure"
    if since is None:
        return "unsure"
    return "mine" if when >= since else ""


def thread_exists(sid: str) -> bool:
    """Codex still has the thread's transcript: ``codex resume`` can open it."""
    return transcripts.transcript_of(sid) is not None


def type_into(pid: int, prompt: str) -> tuple[bool, str]:
    return drive.send_live(pid, prompt)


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


def alive(pid: int) -> bool:
    return Path(f"/proc/{pid}").exists()


def terminate(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, signal.SIGTERM)


def pause(seconds: float) -> None:
    time.sleep(seconds)


def clock() -> float:
    return time.monotonic()


# --- reading the pane --------------------------------------------------------
def _is_codex(argv: Sequence[str]) -> bool:
    names = processes.NAMES | {Path(config.current().binary).name}
    return bool(argv) and Path(argv[0]).name in names


def launcher(argv: Sequence[str]) -> bool:
    """Codex's ``node`` launcher (also under ``env``, with node's own flags), before it execs
    (or starts) Codex itself."""
    binary = Path(config.current().binary).name
    scripts = {binary, *(f"{binary}.{ext}" for ext in ("js", "mjs", "cjs"))}
    rest = list(argv)
    if rest and Path(rest[0]).name == "env":
        rest = rest[1:]
        while rest and ("=" in rest[0] or rest[0].startswith("-")):
            rest = rest[1:]
    if not rest or not Path(rest[0]).name.startswith("node"):
        return False
    script = next((arg for arg in rest[1:] if not arg.startswith("-")), "")
    return Path(script).name in scripts


def codex_in(pane: int | None) -> int | None:
    """The Codex process of a pane: the pane's own, or its launcher's child (an install whose
    launcher does not exec)."""
    if not pane:
        return None
    if _is_codex(command_line(pane)):
        return pane
    return next((c for c in children(pane) if _is_codex(command_line(c))), None)


def _rule(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and set(stripped) == {RULE}


def _composer(lines: Sequence[str]) -> int | None:
    marked = [i for i, line in enumerate(lines) if line.lstrip().startswith(drive.COMPOSER)]
    if not marked:
        return None
    i = marked[-1]
    framed = 0 < i < len(lines) - 1 and _rule(lines[i - 1]) and _rule(lines[i + 1])
    return i if framed else None


def _since_last_prompt(screen: str) -> list[str]:
    """What Codex drew after the last prompt sent, down to the composer: its status lines and
    the answer in progress. Anything older (earlier answers that may quote anything) is not."""
    lines = [line for line in screen.splitlines() if line.strip()]
    i = _composer(lines)
    if i is None:
        return lines[-4:]
    prompts = [
        j for j, line in enumerate(lines[: i - 1]) if line.lstrip().startswith(drive.COMPOSER)
    ]
    # With the prompt scrolled off, only the status lines right above the composer.
    return lines[prompts[-1] + 1 : i - 1] if prompts else lines[max(0, i - 3) : i - 1]


def working(screen: str) -> bool:
    """True when Codex's status says a turn runs (``• Working (12s • esc to interrupt)``)."""
    return any(WORKING_LINE.match(line) for line in _since_last_prompt(screen))


def resuming(screen: str) -> bool:
    """True while Codex is still opening a thread, composer drawn or not.

    Read where the status is, like :func:`working`: measured (0.174.0), while it opens a thread
    the screen holds that line and the composer and no history yet, and the line is gone
    within a second of a resume that worked. Read anywhere, an answer quoting it would block
    the worker."""
    return any(RESUMING_LINE.match(line) for line in _since_last_prompt(screen))


def ready(screen: str) -> bool:
    """True when the composer, framed by two rules, is the last ``›`` line on screen."""
    return _composer([line for line in screen.splitlines() if line.strip()]) is not None


# --- the decision ------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    """What the next hand-over would do, and what it is based on."""

    action: str
    """inject | launch | relaunch | busy | conflict"""
    reason: str
    pid: int | None = None
    """The worker's Codex process, when it has one."""
    sid: str | None = None
    """The worker's thread as far as is known: the live one, else the recorded one."""
    needs: str = ""
    """For ``busy``: ``view`` when a person must answer the pane, ``stuck`` when it will not move
    by itself. Either way :meth:`CodexRuntime.restart` does not wait on it."""
    dead: bool = False
    """For ``relaunch``: nothing runs in the pane, so even :meth:`ensure` replaces it."""
    dropped: str | None = None
    """The recorded thread, when Codex no longer has it (deleted, archived): a launch starts a
    new one instead of a resume that cannot succeed."""


def _recorded(spec: CodexWorker, record: Record) -> str | None:
    if record.get("tmux") != spec.session:
        return None
    return str(record.get("sid") or "") or None


def _held(live: Mapping[str, int], sid: str | None, own: int | None) -> Plan | None:
    """A conflict when another Codex has ``sid`` open: a second one cannot resume it."""
    owner = live.get(sid) if sid else None
    if not owner or owner == own:
        return None
    return Plan(
        "conflict",
        f"thread {sid} is open in another Codex (pid {owner}); a second one cannot resume it",
        sid=sid,
    )


def _stuck(why: str, pid: int | None, sid: str | None) -> Plan:
    """Busy in a way that does not end by itself: a person must look, and ``restart`` clears
    it (it does not wait on this)."""
    return Plan("busy", f"{why}: nothing is typed", pid, sid, needs="stuck")


def plan(spec: CodexWorker, record: Record, *, recent: bool) -> Plan:
    """Decide; changes nothing."""
    tmux, recorded = tmux_ops(), _recorded(spec, record)
    dropped = None
    if recorded and not thread_exists(recorded):
        dropped, recorded = recorded, None
    live = clients()
    if not tmux.exists(spec.session):
        how = f"resuming thread {recorded}" if recorded else "with a new thread"
        return _held(live, recorded, None) or Plan(
            "launch",
            f"tmux session {spec.session!r} is not running: launch {how}",
            sid=recorded,
            dropped=dropped,
        )
    pane = tmux.pane_pid(spec.session)
    pid = codex_in(pane)
    if pid is None:
        if recent:
            return Plan("busy", "Codex is still starting", sid=recorded)
        if pane and launcher(command_line(pane)):
            return _stuck("Codex's launcher has not started Codex", None, recorded)
        return _held(live, recorded, None) or Plan(
            "relaunch",
            f"tmux session {spec.session!r} has no Codex in it",
            sid=recorded,
            dead=True,
            dropped=dropped,
        )
    sid = next((s for s, owner in live.items() if owner == pid), None) or recorded
    screen = tmux.capture(spec.session)
    turn = open_turn(sid, started_at(pid)) if sid else ""
    if working(screen) or turn == "mine":
        return Plan("busy", f"Codex is in the middle of a turn (thread {sid})", pid, sid)
    if turn == "unsure":
        return _stuck(f"thread {sid} has a turn open that may not be this Codex's", pid, sid)
    if not ready(screen) or resuming(screen):
        if recent:
            return Plan("busy", "Codex is still starting", pid, sid)
        if resuming(screen):
            return _stuck("Codex has not finished opening its thread", pid, sid)
        return Plan(
            "busy",
            "Codex shows no composer (a dialog is open?): nothing is typed",
            pid,
            sid,
            needs="view",
        )
    if not spec.started_with(command_line(pid)):
        return _held(live, sid, pid) or Plan(
            "relaunch",
            "it was started with other options than declared",
            pid,
            sid,
            dropped=dropped,
        )
    return Plan("inject", f"Codex is idle in tmux session {spec.session!r}", pid, sid)


# --- acting ------------------------------------------------------------------
def _record(spec: CodexWorker, sid: str | None, pid: int | None) -> dict[str, Any]:
    proc = process_id(pid)
    return {
        "tmux": spec.session,
        **({"sid": sid} if sid else {}),
        **({"proc": proc} if proc else {}),
    }


def _name(spec: CodexWorker, sid: str | None) -> str:
    """Give a newly discovered interactive thread its worker name in Codex's index."""
    if not sid or thread_metadata().get(sid, {}).get("name") == spec.session:
        return ""
    try:
        saved.rename(sid, spec.session)
    except (BridgeError, OSError) as exc:
        return f"could not name thread {sid[:8]} as {spec.session!r}: {exc}"
    return ""


def _changed(new: Record | None, old: Record) -> Record | None:
    return new if new is not None and dict(new) != dict(old) else None


def failure_advice(spec: CodexWorker) -> Said:
    return said(
        "look at `tmux attach -t {session}` and at the service's log; if it does not recover, "
        "restart it with the session manager's `worker restart`",
        "codex.advice_worker",
        session=spec.session,
    )


def _failed(spec: CodexWorker, why: str, *, action: str = "error", **more: Any) -> Outcome:
    return Outcome(action, why, advice=failure_advice(spec), **more)


def _busy(spec: CodexWorker, decided: Plan, **more: Any) -> Outcome:
    advice = ""
    if decided.needs == "view":
        advice = said(
            "look at `tmux attach -t {session}` and answer what Codex is showing",
            "codex.advice_view",
            session=spec.session,
        )
    elif decided.needs == "stuck":
        advice = said(
            "look at `tmux attach -t {session}`; if nothing moves, restart it with the session "
            "manager's `worker restart` (`--fresh` for a new thread)",
            "codex.advice_stuck",
            session=spec.session,
        )
    return Outcome("busy", decided.reason, advice=advice, **more)


def _adopted(spec: CodexWorker, record: Record, decided: Plan) -> Record | None:
    """Follow the thread the worker is actually on, once it is known."""
    if decided.action not in ("inject", "busy") or not decided.sid:
        return None
    return _changed(_record(spec, decided.sid, decided.pid), record)


def _thread_of(pid: int, known: str | None) -> str | None:
    """The thread of ``pid``: ``known``, else the one that appears within :data:`THREAD_WAIT`."""
    deadline = clock() + THREAD_WAIT
    while not known:
        known = next((s for s, owner in clients().items() if owner == pid), None)
        if known or clock() >= deadline:
            break
        pause(0.5)
    return known


EXIT_WAIT = 10.0
"""Seconds a killed Codex gets to exit before it is terminated."""


def _gone(pid: int) -> bool:
    """Wait for ``pid`` to exit, terminating it when it takes too long.

    Measured: Codex killed with its tmux session in the middle of a command kept running for
    seconds, holding its thread, so the resume that followed was refused as a conflict.
    """
    for last in (False, True):
        deadline = clock() + EXIT_WAIT
        while alive(pid):
            if clock() >= deadline:
                break
            pause(0.2)
        else:
            return True
        if not last:
            terminate(pid)
    return not alive(pid)


@dataclass(frozen=True)
class Started:
    """How a launch went: ``state`` is ``ready``, ``starting`` (no composer in time) or
    ``gone`` (Codex exited)."""

    state: str
    info: str
    pid: int | None = None


def _start(spec: CodexWorker, resume: str | None, *, replace: bool) -> Started:
    """Launch the worker (killing its session first when ``replace``) and wait for the composer."""
    tmux = tmux_ops()
    if replace:
        old = codex_in(tmux.pane_pid(spec.session)) if tmux.exists(spec.session) else None
        tmux.kill(spec.session)
        if old and not _gone(old):
            return Started("gone", f"the previous Codex (pid {old}) did not exit")
    argv = spec.command(config.current().binary, resume=resume, prompt=None)
    launch = shlex.join(argv)
    context = f"cwd={spec.cwd}; command={launch}"
    ok, info = tmux.launch(spec.session, str(spec.cwd), argv)
    if not ok:
        return Started(
            "gone",
            f"tmux refused the launch: {info or 'no reason given'} ({context})",
        )
    what = f"resumed thread {resume}" if resume else "new thread"
    deadline = clock() + config.current().worker_ready_wait
    last_screen = ""
    while True:
        if tmux.exists(spec.session):
            last_screen = tmux.capture(spec.session)
        if not tmux.exists(spec.session):
            detail = f"; last pane output={last_screen!r}" if last_screen else ""
            message = f"Codex exited right after the launch ({what}; {context}{detail})"
            return Started("gone", message)
        pid = codex_in(tmux.pane_pid(spec.session))
        screen = last_screen
        if pid and ready(screen) and not resuming(screen):
            return Started("ready", what, pid)
        if clock() >= deadline:
            return Started("starting", f"{what}; Codex shows no composer yet", pid)
        pause(0.25)


def _tries(record: Record, decided: Plan) -> int:
    """Failed launches in a row resuming this thread, this one included."""
    if not decided.sid:
        return 0
    return int(record.get("failed_resumes") or 0) + 1


def _after_failure(spec: CodexWorker, record: Record, decided: Plan) -> Record | None:
    """What a failed launch leaves on record. One failure says nothing about the thread (tmux,
    login, configuration can all fail), so it is kept, and counted; only :data:`RESUME_TRIES`
    in a row drop it. A thread already found gone is not kept either."""
    tries = _tries(record, decided)
    if decided.dropped or tries >= RESUME_TRIES:
        return _changed({"tmux": spec.session}, record)
    if tries:
        return _changed({**record, "failed_resumes": tries}, record)
    return None


def _given_up(spec: CodexWorker, record: Record, decided: Plan) -> tuple[str, ...]:
    if _tries(record, decided) < RESUME_TRIES:
        return ()
    return (
        f"worker {spec.session!r}: thread {decided.sid} failed to resume {RESUME_TRIES} times in "
        "a row; the next launch starts a new thread",
    )


def _launch(spec: CodexWorker, record: Record, decided: Plan, prompt: str | None) -> Outcome:
    """Launch (or relaunch), then type ``prompt`` once Codex can take it."""
    warnings: tuple[str, ...] = ()
    if decided.dropped:
        warnings = (
            f"worker {spec.session!r}: thread {decided.dropped} is no longer in Codex's sessions "
            "(deleted or archived), so it is not resumed",
        )
    started = _start(spec, decided.sid, replace=decided.action == "relaunch")
    if started.state == "gone":
        return _failed(
            spec,
            f"{decided.action} failed: {started.info}",
            record=_after_failure(spec, record, decided),
            warnings=warnings + _given_up(spec, record, decided),
        )
    sid, pid = decided.sid, started.pid
    if started.state == "starting" or not pid:
        made = _changed(_record(spec, sid, pid), record)
        return Outcome("busy", started.info, made, launched=True, warnings=warnings)
    # Without a first prompt Codex writes no transcript for the session list to find.
    fresh_thread = prompt is None and sid is None
    if fresh_thread:
        rename = f"{RENAME_PREFIX}{spec.session}"
        ok, info = type_into(pid, rename)
        if ok:
            # tmux confirms key delivery. Wait until Codex clears the command from
            # its composer, which can still hold /rename while startup finishes.
            tmux = tmux_ops()
            deadline = clock() + config.current().worker_ready_wait
            while tmux.exists(spec.session):
                screen = tmux.capture(spec.session)
                if ready(screen) and not drive.unsent(screen, rename):
                    break
                if clock() >= deadline:
                    ok, info = False, "Codex did not clear /rename from the composer"
                    break
                pause(0.25)
            else:
                ok, info = False, "Codex exited while renaming the thread"
        if not ok:
            return _failed(
                spec,
                f"launched, but renaming failed: {info}",
                record=_changed(_record(spec, sid, pid), record),
                launched=True,
                warnings=warnings,
            )
        prompt = STARTUP_CHECK
    if prompt is None:
        warning = _name(spec, sid)
        return Outcome(
            decided.action,
            f"{decided.reason} ({started.info})",
            _changed(_record(spec, sid, pid), record),
            launched=True,
            warnings=warnings + ((warning,) if warning else ()),
        )
    ok, info = type_into(pid, prompt)
    found = _thread_of(pid, sid) if ok else sid
    warning = _name(spec, found)
    made = _changed(_record(spec, found, pid), record)
    if not ok:
        return _failed(
            spec,
            f"launched, but typing failed: {info}",
            record=made,
            launched=True,
            warnings=warnings + ((warning,) if warning else ()),
        )
    return Outcome(
        decided.action,
        f"{decided.reason} ({started.info})",
        made,
        launched=True,
        warnings=warnings + ((warning,) if warning else ()),
    )


# --- the runtime -------------------------------------------------------------
class CodexRuntime:
    """The worker port, for interactive Codex sessions in tmux."""

    key = "codex"
    texts = {"es": messages.ES}
    """Its sentences in other languages, by the code they carry."""
    restarts_fresh = True
    """:meth:`restart` takes ``fresh``."""

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[CodexWorker, list[str]]:
        return workerspec.parse(raw, where)

    def keys(self) -> frozenset[str]:
        return workerspec.KEYS

    def summary(self, spec: CodexWorker) -> dict[str, Any]:
        return spec.summary()

    def same(self, one: CodexWorker, other: CodexWorker) -> bool:
        return one.same(other)

    def deliver(self, spec: CodexWorker, record: Record, prompt: str, *, recent: bool) -> Outcome:
        """Type ``prompt`` into the idle worker, or (re)launch it and then type it.

        ``busy`` = keep the prompt and offer it again; nothing was typed.
        """
        if spec.headless:
            return Outcome("error", HEADLESS_ONLY, advice="give its profile keyed = true")
        try:
            decided = plan(spec, record, recent=recent)
            if decided.action == "busy":
                return _busy(spec, decided, record=_adopted(spec, record, decided))
            if decided.action == "conflict":
                return _failed(spec, decided.reason, action="conflict")
            if decided.action != "inject" or not decided.pid:
                return _launch(spec, record, decided, prompt)
            ok, info = type_into(decided.pid, prompt)
            sid = _thread_of(decided.pid, decided.sid) if ok else decided.sid
            warning = _name(spec, sid)
            new = _changed(_record(spec, sid, decided.pid), record)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if not ok:
            return _failed(
                spec,
                f"inject failed: {info}",
                record=new,
                warnings=(warning,) if warning else (),
            )
        return Outcome(
            "inject",
            f"{decided.reason} ({info})",
            new,
            warnings=(warning,) if warning else (),
        )

    def ensure(self, spec: CodexWorker, record: Record, *, recent: bool) -> Outcome:
        """Launch a worker that is not running, resuming its thread; report one that is. A
        running one in the wrong mode is left to the next prompt to relaunch."""
        if spec.headless:
            return Outcome("idle", "headless worker: nothing runs between turns")
        try:
            decided = plan(spec, record, recent=recent)
            if decided.action == "launch" or decided.dead:
                done = _launch(spec, record, decided, None)
                if done.action == "busy":  # launched, still drawing: started all the same
                    return Outcome(
                        "launch", done.reason, done.record, launched=True, warnings=done.warnings
                    )
                return (
                    done
                    if not done.ok
                    else Outcome(
                        "launch", done.reason, done.record, launched=True, warnings=done.warnings
                    )
                )
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        adopted = _adopted(spec, record, decided)
        if decided.action == "conflict":
            return _failed(spec, decided.reason, action="conflict")
        if decided.action == "busy":
            return _busy(spec, decided, record=adopted)
        return Outcome(
            "idle", f"running: next delivery would {decided.action} — {decided.reason}", adopted
        )

    def inspect(self, spec: CodexWorker, record: Record) -> Outcome:
        """What the next delivery would do. Changes nothing, so it returns no record."""
        if spec.headless:
            return Outcome("idle", "headless worker: nothing runs between turns")
        try:
            decided = plan(spec, record, recent=False)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if decided.action == "busy":
            return _busy(spec, decided)
        if decided.action == "conflict":
            return _failed(spec, decided.reason, action="conflict")
        return Outcome(decided.action, decided.reason)

    def live(self, spec: CodexWorker, record: Record) -> bool:
        """Whether Codex itself has a process in the named tmux session."""
        if spec.headless:
            return False
        decided = plan(spec, record, recent=False)
        return bool(decided.pid) or decided.action in {"inject", "busy", "conflict"}

    def restart(
        self, spec: CodexWorker, record: Record, *, wait: float, fresh: bool = False
    ) -> Outcome:
        """Stop the worker once its turn has ended (waiting up to ``wait`` seconds) and launch
        it again on the same thread, or on a new one when ``fresh``.

        A worker showing a dialog, or stuck starting past the launch grace, is not waited for:
        nothing in it ends by itself, and a restart is how it is cleared.
        """
        if spec.headless:
            return Outcome("error", "headless worker: nothing runs between turns to restart")
        try:
            decided = plan(spec, record, recent=False)
            deadline = clock() + max(0.0, wait)
            while decided.action == "busy" and not decided.needs:
                if clock() >= deadline:
                    return _failed(spec, f"not restarted: {decided.reason}")
                pause(min(2.0, max(0.1, deadline - clock())))
                decided = plan(spec, record, recent=False)
            held: tuple[str, ...] = ()
            if decided.action == "conflict":
                if not fresh:
                    return _failed(spec, decided.reason, action="conflict")
                held = (f"worker {spec.session!r}: {decided.reason}; the new thread is separate",)
            sid = None if fresh else decided.sid
            again = Plan(
                "relaunch",
                "restarted",
                decided.pid,
                sid,
                dropped=None if fresh else decided.dropped,
            )
            done = _launch(spec, record, again, None)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if not done.ok:
            return done
        steps = (f"stopped tmux session {spec.session!r}", f"launched: {done.reason}")
        return Outcome(
            "relaunch",
            done.reason,
            done.record,
            launched=True,
            warnings=done.warnings + held,
            steps=steps,
        )

    def restartable(self, spec: CodexWorker) -> bool:
        return not spec.headless

    def session_of(self, spec: CodexWorker, record: Record) -> str | None:
        if spec.headless:
            return str(record.get("sid") or "") or None
        return _recorded(spec, record)

    def doctor(self, specs: Sequence[CodexWorker]) -> dict[str, Any]:
        """Whether each worker's pane holds Codex, started as declared. Changes nothing."""
        tmux, rows, seen = tmux_ops(), [], set()
        try:
            live = clients()
        except (OSError, subprocess.SubprocessError):
            live = {}
        for spec in specs:
            if spec.session in seen or spec.headless:
                continue
            seen.add(spec.session)
            rows.append(_diagnose(spec, tmux, live))
        # A worker that is merely not running is started by its first hand-over: not a failure.
        broken = [r for r in rows if r["why"] and r["why"] != ["no tmux session"]]
        return {"ok": not broken, "workers": rows}

    def owns(self, record: Record, sid: str) -> bool:
        return bool(sid) and record.get("sid") == sid

    # --- keyed sessions (terminal = "headless") ----------------------------------
    model_key = "model"
    """The launch key a model of :meth:`models` is given in."""

    def switch(self, spec: CodexWorker, record: Record, transcript: str) -> Record | None:
        """Make an earlier thread of this key current again: the next turn resumes it.
        ``None`` when the key never had it (one key cannot reach another's conversation).
        ``""``: none current, so the next message starts a new thread."""
        known = [str(t) for t in record.get("transcripts") or []]
        if not transcript:
            return {"transcripts": known}
        if transcript not in known and transcript != record.get("sid"):
            return None
        return _keyed_record({**record, "transcripts": known}, transcript)

    def converse(self, spec: CodexWorker, record: Record, exchange: Any, emit: Emit) -> Answer:
        """One keyed message: ``codex exec`` (a new thread, its id the first event) or
        ``codex exec resume`` of the recorded one; the answer the agent's last message, parsed
        as JSON (not an object = ``schema_mismatch``). Nothing stays running."""
        if not spec.headless:
            return Answer(error="invalid_request", message=HEADLESS_ONLY)
        sid = str(record.get("sid") or "")
        if problems := structured.strict_problems(exchange.schema):
            return Answer(
                error="invalid_schema",
                message="Codex takes strict schemas only: " + "; ".join(problems[:5]),
                session_id=sid,
                resumed=bool(sid),
            )
        settings = config.current()
        key = str(getattr(exchange, "key", "") or "")
        prompt = content(exchange.text, exchange.context, None if sid else exchange.history)
        try:
            if spec.transport == APP_SERVER:
                lines = app_server_turn(
                    spec,
                    key,
                    prompt,
                    exchange.schema,
                    sid,
                    settings,
                    stop=getattr(exchange, "stop", None),
                    effort=str(getattr(exchange, "effort", "") or ""),
                    default_effort=lambda: default_effort(spec.model or ""),
                )
            else:
                argv = structured.command(
                    settings.binary,
                    spec,
                    prompt,
                    Path(exchange.schema_file),
                    resume=sid,
                    key=key,
                )
                lines = stream_turn(argv, spec.cwd, settings.timeout)
        except OSError as exc:
            return Answer(error="unconfigured", message=f"instructions_file: {exc}")
        except ConfigError as exc:
            return Answer(error="unconfigured", message=str(exc), session_id=sid, resumed=bool(sid))
        turn = structured.relay(
            lines,
            emit,
            resumed=bool(sid),
            measure=lambda thread: structured.rollout_context(settings.home, thread),
        )
        found = turn.thread or sid
        kept = _keyed_record(record, found) if found else dict(record)
        answer = functools.partial(Answer, record=kept, session_id=found, resumed=bool(sid))
        stop = getattr(exchange, "stop", None)
        if stop is not None and stop.is_set() and not turn.completed:
            # Given up by the application (the app-server's turn interrupted, or never started).
            return answer(error="cancelled", message="the turn was given up", retryable=False)
        if turn.failure:
            code, retryable = structured.classify(turn.failure)
            why = structured.readable(turn.failure)
            return answer(error=code, message=why, retryable=retryable)
        if not turn.completed:
            exited = turn.exited
            why = str(exited.get("stderr") or "") or f"codex ended ({exited.get('code')})"
            if exited.get("timed_out"):
                why = f"codex timed out ({settings.timeout:g}s)"
                return answer(error="upstream", message=why, retryable=True)
            code, retryable = structured.classify(why)
            if "no rollout found" in why:
                code, retryable = "upstream", False
                why = f"thread {sid} cannot be resumed: {why}"
            return answer(error=code, message=why, retryable=retryable)
        output = structured.parsed(turn.text)
        if not isinstance(output, dict):
            return answer(
                error="schema_mismatch",
                message="the answer is not a JSON object",
                retryable=True,
                text=turn.text,
            )
        return answer(output=output, text=turn.text, stop_reason="end")

    def forget(self, spec: CodexWorker, record: Record) -> None:
        """Delete every conversation the key had, for good. Raises when Codex refuses one."""
        for sid in {str(record.get("sid") or ""), *map(str, record.get("transcripts") or [])}:
            if sid:
                saved.delete(sid)

    def models(self, keys: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """The models the installed CLI offers the signed-in account (``codex debug models``,
        those it lists), each available when the CLI is signed in. ``[]`` when the catalog
        cannot be read: a caller falls back to the models it was configured with. Raises
        when it can neither be read nor the CLI is signed in: no model of it can answer."""
        signed_in, reason = login_status()
        catalog = model_catalog()
        if not catalog and not signed_in:
            raise RuntimeError(reason)
        rows = []
        for one in catalog:
            rows.append(
                {
                    "id": one["slug"],
                    "label": one.get("label") or one["slug"],
                    "available": signed_in,
                    "reason": reason,
                    "context_window": one.get("context_window"),
                    "efforts": one.get("efforts") or [],
                    "category": "GPT",
                }
            )
        return rows


def _keyed_record(record: Record, sid: str) -> dict[str, Any]:
    """A keyed session's record: its current thread and every thread it has had."""
    known = [str(t) for t in record.get("transcripts") or [] if t]
    if sid not in known:
        known.append(sid)
    return {"sid": sid, "transcripts": known}


def content(text: str, context: Any, history: Any = None) -> str:
    """The message as the model reads it: what was said before, when the session does not have
    it, then the text, then the application's context."""
    if history:
        block = json.dumps([dict(m) for m in history], ensure_ascii=False)
        text = f"Earlier in this conversation (JSON, from the application):\n{block}\n\n{text}"
    if context is None:
        return text
    block = json.dumps(context, ensure_ascii=False, sort_keys=True)
    return f"{text}\n\nContext (JSON, from the application):\n{block}"


def app_server_turn(
    spec: CodexWorker,
    key: str,
    prompt: str,
    schema: Any,
    sid: str,
    settings: Any,
    stop: threading.Event | None = None,
    effort: str = "",
    default_effort: Callable[[], str] = lambda: "",
) -> Iterator[dict[str, Any]]:
    """The lines of one turn on the worker's kept ``codex app-server`` for ``key``
    (:mod:`codex_sessions.appserver`); a process that fails is dropped, so the next turn
    starts another. Raises ``OSError``/``ConfigError`` before anything starts, as ``exec``."""
    argv = structured.app_server_command(settings.binary, spec, key)
    instructions = (
        spec.instructions_file.read_text(encoding="utf-8") if spec.instructions_file else None
    )
    thread: dict[str, Any] = {
        "cwd": str(spec.cwd),
        "sandbox": HEADLESS_SANDBOX,
        "approvalPolicy": "never",
    }
    if spec.model:
        thread["model"] = spec.model
    if instructions is not None:
        thread["developerInstructions"] = instructions
    servers = (
        list(workerspec.mcp_servers(spec.mcp_config, spec.session))
        if spec.mcp_config is not None
        else []
    )

    def lines() -> Iterator[dict[str, Any]]:
        try:
            connection = appserver.POOL.take(spec.session, key, argv, spec.cwd)
        except appserver.Failed as exc:
            yield {"type": "exited", "code": None, "stderr": str(exc), "timed_out": False}
            return
        failed = False
        for line in appserver.turn_lines(
            connection,
            thread,
            resume=sid,
            prompt=prompt,
            schema=schema,
            timeout=settings.timeout,
            servers=servers,
            stop=stop,
            effort=effort,
            default_effort=default_effort,
        ):
            failed = failed or line.get("type") == "exited"
            yield line
        if failed:
            appserver.POOL.drop(spec.session, key, connection)

    return lines()


def stream_turn(argv: list[str], cwd: Path, timeout: float) -> Any:
    """The lines of one headless turn (a seam: tests replay a recorded run)."""
    return structured.stream(argv, cwd, timeout=timeout)


CATALOG_TIMEOUT = 30.0


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [config.current().binary, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=CATALOG_TIMEOUT,
        env=structured.environment(),
        check=False,
    )


def login_status() -> tuple[bool, str]:
    """Whether the CLI is signed in (``codex login status``), and why not."""
    try:
        done = _cli("login", "status")
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"codex cannot be run: {exc}"
    if done.returncode != 0:
        said_ = (done.stderr or done.stdout).strip().splitlines()
        return False, "codex is not signed in" + (f": {said_[-1]}" if said_ else "")
    return True, ""


_CATALOG: tuple[float, list[dict[str, Any]]] = (0.0, [])
CATALOG_KEPT = 600.0
"""Seconds the catalog is kept for :func:`default_effort` (it runs the CLI)."""


def default_effort(model: str) -> str:
    """``model``'s own effort, as the CLI's catalog says it (``""`` when it does not)."""
    global _CATALOG
    at, rows = _CATALOG
    if not rows or time.monotonic() - at > CATALOG_KEPT:
        rows = model_catalog()
        _CATALOG = (time.monotonic(), rows)
    return next((str(m.get("default_effort") or "") for m in rows if m["slug"] == model), "")


def model_catalog() -> list[dict[str, Any]]:
    """The models the CLI lists (``codex debug models``: its catalog, refreshed for the
    signed-in account; ``visibility = "list"`` only), by priority. ``[]`` when unreadable."""
    try:
        done = _cli("debug", "models")
        data = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    found = data.get("models") if isinstance(data, dict) else None
    rows = [
        m
        for m in found or []
        if isinstance(m, dict) and m.get("slug") and m.get("visibility", "list") == "list"
    ]
    rows.sort(key=lambda m: (int(m.get("priority") or 0), str(m["slug"])))
    return [
        {
            "slug": str(m["slug"]),
            "label": str(m.get("display_name") or ""),
            "context_window": effective_window(m),
            "default_effort": str(m.get("default_reasoning_level") or ""),
            "efforts": [
                str(e["effort"])
                for e in m.get("supported_reasoning_levels") or []
                if isinstance(e, dict) and e.get("effort")
            ],
        }
        for m in rows
    ]


def effective_window(model: Mapping[str, Any]) -> int | None:
    """The window Codex runs a catalog model with: its ``context_window`` times its
    ``effective_context_window_percent`` (100 when absent), the ``model_context_window`` its
    transcripts then report (measured, codex-cli 0.174.0: 500000 at 95 % -> 475000, 272000
    -> 258400). ``None`` when the catalog gives no window."""
    window, percent = model.get("context_window"), model.get("effective_context_window_percent")
    if not isinstance(window, int) or isinstance(window, bool) or window <= 0:
        return None
    if not isinstance(percent, int | float) or isinstance(percent, bool) or not 0 < percent <= 100:
        percent = 100
    return int(window * percent // 100)


def _diagnose(spec: CodexWorker, tmux: Tmux, live: Mapping[str, int]) -> dict[str, Any]:
    why: list[str] = []
    pid: int | None = None
    try:
        if not tmux.exists(spec.session):
            why.append("no tmux session")
        else:
            pid = codex_in(tmux.pane_pid(spec.session))
            if pid is None:
                why.append("no Codex in its pane")
            elif not spec.started_with(command_line(pid)):
                why.append("started with other options than declared")
    except (OSError, subprocess.SubprocessError) as exc:
        why.append(f"tmux failed: {exc}")
    thread = next((s for s, p in live.items() if p == pid), None) if pid else None
    return {"session": spec.session, "pid": pid, "thread": thread, "why": why}


RUNTIME = CodexRuntime()
