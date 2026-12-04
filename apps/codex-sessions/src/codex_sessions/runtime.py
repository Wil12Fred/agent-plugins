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
import os
import signal
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from opscore.said import Said, said
from terminals import Tmux

from codex_sessions import config, drive, messages, processes, transcripts, workerspec
from codex_sessions.workerspec import CodexWorker

Record = Mapping[str, Any]

PRIVATE_VARS = ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")
"""What Codex exports to the commands it runs. A worker launched from such a command must not
start out believing it is inside another session's sandbox."""
WORKING = "esc to interrupt"
"""What Codex shows while a turn runs (0.174.0)."""
RESUMING = "Resuming session"
"""What Codex shows, composer and all, while it opens a thread it may yet fail to open
(measured: an unknown id is drawn ready, then quits with "No saved session found")."""
RULE = "─"
THREAD_WAIT = 5.0
"""Seconds to wait, after typing a worker's first prompt, for its new thread to be known."""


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
        private=lambda name: name in PRIVATE_VARS,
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


def turn_since(sid: str, since: float | None) -> bool:
    """True while a turn of ``sid`` that this process wrote has not ended.

    Measured: a turn cut short by a kill stays open in the transcript, also after the thread
    is resumed; counting it made the worker busy for good.
    """
    path = transcripts.transcript_of(sid)
    found = transcripts.turn(path, "") if path else None
    if not found or not found.running:
        return False
    try:
        when = datetime.fromisoformat(found.at.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    # Unknown start: the screen decides; an open turn from a previous process must not.
    return since is not None and when >= since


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
    """Codex's ``node`` launcher, before it execs (or starts) Codex itself."""
    binary = Path(config.current().binary).name
    return (
        len(argv) > 1
        and Path(argv[0]).name.startswith("node")
        and Path(argv[1]).name in {binary, f"{binary}.js"}
    )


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


def working(screen: str) -> bool:
    """True when the status line just above the composer says a turn runs. Only there: an
    answer on screen may quote the words."""
    lines = [line for line in screen.splitlines() if line.strip()]
    i = _composer(lines)
    status = lines[max(0, i - 3) : i - 1] if i is not None else lines[-4:]
    return any(WORKING in line for line in status)


def picker(screen: str) -> bool:
    """Rows marked ``›`` with no composer: Codex's session picker."""
    lines = [line for line in screen.splitlines() if line.strip()]
    return _composer(lines) is None and any(
        line.lstrip().startswith(drive.COMPOSER) for line in lines
    )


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
    """For ``busy``: ``view`` when a person must look at the pane."""
    dead: bool = False
    """For ``relaunch``: nothing runs in the pane, so even :meth:`ensure` replaces it."""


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


def plan(spec: CodexWorker, record: Record, *, recent: bool) -> Plan:
    """Decide; changes nothing."""
    tmux, recorded = tmux_ops(), _recorded(spec, record)
    live = clients()
    if not tmux.exists(spec.session):
        how = f"resuming thread {recorded}" if recorded else "with a new thread"
        return _held(live, recorded, None) or Plan(
            "launch", f"tmux session {spec.session!r} is not running: launch {how}", sid=recorded
        )
    pane = tmux.pane_pid(spec.session)
    pid = codex_in(pane)
    if pid is None:
        if recent or (pane and launcher(command_line(pane))):
            return Plan("busy", "Codex is still starting", sid=recorded)
        return _held(live, recorded, None) or Plan(
            "relaunch", f"tmux session {spec.session!r} has no Codex in it", sid=recorded, dead=True
        )
    sid = next((s for s, owner in live.items() if owner == pid), None) or recorded
    screen = tmux.capture(spec.session)
    if working(screen) or (sid and turn_since(sid, started_at(pid))):
        return Plan("busy", f"Codex is in the middle of a turn (thread {sid})", pid, sid)
    if not ready(screen) or RESUMING in screen:
        if recent or RESUMING in screen:
            return Plan("busy", "Codex is still starting", pid, sid)
        return Plan(
            "busy",
            "Codex shows no composer (a dialog or the session picker is open): nothing is typed",
            pid,
            sid,
            needs="view",
        )
    if not spec.started_with(command_line(pid)):
        return _held(live, sid, pid) or Plan(
            "relaunch", "it was started with other options than declared", pid, sid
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
    unresumable: bool = False
    """The thread it was asked to resume cannot be: Codex quit on it, or showed its picker."""


def _start(spec: CodexWorker, resume: str | None, *, replace: bool) -> Started:
    """Launch the worker (killing its session first when ``replace``) and wait for the composer."""
    tmux = tmux_ops()
    if replace:
        old = codex_in(tmux.pane_pid(spec.session)) if tmux.exists(spec.session) else None
        tmux.kill(spec.session)
        if old and not _gone(old):
            return Started("gone", f"the previous Codex (pid {old}) did not exit")
    argv = spec.command(config.current().binary, resume=resume, prompt=None)
    ok, info = tmux.launch(spec.session, str(spec.cwd), argv)
    if not ok:
        return Started("gone", f"tmux refused the launch: {info or 'no reason given'}")
    what = f"resumed thread {resume}" if resume else "new thread"
    deadline = clock() + config.current().worker_ready_wait
    while True:
        if not tmux.exists(spec.session):
            return Started(
                "gone", f"Codex exited right after the launch ({what})", unresumable=bool(resume)
            )
        pid = codex_in(tmux.pane_pid(spec.session))
        screen = tmux.capture(spec.session)
        if pid and ready(screen) and RESUMING not in screen:
            return Started("ready", what, pid)
        if clock() >= deadline:
            if resume and pid and picker(screen):
                # Measured: a thread Codex cannot open shows the session picker instead.
                tmux.kill(spec.session)
                return Started("gone", f"Codex could not open thread {resume}", unresumable=True)
            return Started("starting", f"{what}; Codex shows no composer yet", pid)
        pause(0.25)


def _launch(spec: CodexWorker, record: Record, decided: Plan, prompt: str | None) -> Outcome:
    """Launch (or relaunch), then type ``prompt`` once Codex can take it."""
    started = _start(spec, decided.sid, replace=decided.action == "relaunch")
    if started.state == "gone":
        warnings: tuple[str, ...] = ()
        new: Record | None = None
        if decided.sid and started.unresumable:
            # A thread that cannot be resumed would be retried, and fail, at every prompt. Any
            # other failure (tmux, an old Codex that will not exit) says nothing about it.
            new = _changed({"tmux": spec.session}, record)
            warnings = (
                f"worker {spec.session!r}: thread {decided.sid} could not be resumed; "
                "the next launch starts a new thread",
            )
        return _failed(
            spec, f"{decided.action} failed: {started.info}", record=new, warnings=warnings
        )
    sid, pid = decided.sid, started.pid
    if started.state == "starting" or not pid:
        made = _changed(_record(spec, sid, pid), record)
        return Outcome("busy", started.info, made, launched=True)
    if prompt is None:
        return Outcome(
            decided.action,
            f"{decided.reason} ({started.info})",
            _changed(_record(spec, sid, pid), record),
            launched=True,
        )
    ok, info = type_into(pid, prompt)
    made = _changed(_record(spec, _thread_of(pid, sid) if ok else sid, pid), record)
    if not ok:
        return _failed(spec, f"launched, but typing failed: {info}", record=made, launched=True)
    return Outcome(decided.action, f"{decided.reason} ({started.info})", made, launched=True)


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
            new = _changed(_record(spec, sid, decided.pid), record)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if not ok:
            return _failed(spec, f"inject failed: {info}", record=new)
        return Outcome("inject", f"{decided.reason} ({info})", new)

    def ensure(self, spec: CodexWorker, record: Record, *, recent: bool) -> Outcome:
        """Launch a worker that is not running, resuming its thread; report one that is. A
        running one in the wrong mode is left to the next prompt to relaunch."""
        try:
            decided = plan(spec, record, recent=recent)
            if decided.action == "launch" or decided.dead:
                done = _launch(spec, record, decided, None)
                if done.action == "busy":  # launched, still drawing: started all the same
                    return Outcome("launch", done.reason, done.record, launched=True)
                return (
                    done
                    if not done.ok
                    else Outcome("launch", done.reason, done.record, launched=True)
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
        try:
            decided = plan(spec, record, recent=False)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if decided.action == "busy":
            return _busy(spec, decided)
        if decided.action == "conflict":
            return _failed(spec, decided.reason, action="conflict")
        return Outcome(decided.action, decided.reason)

    def restart(
        self, spec: CodexWorker, record: Record, *, wait: float, fresh: bool = False
    ) -> Outcome:
        """Stop the worker once its turn has ended (waiting up to ``wait`` seconds) and launch
        it again on the same thread, or on a new one when ``fresh``.

        A worker showing a dialog or the session picker is not waited for: nothing in it ends
        by itself, and a restart is how it is cleared.
        """
        try:
            decided = plan(spec, record, recent=False)
            deadline = clock() + max(0.0, wait)
            while decided.action == "busy" and decided.needs != "view":
                if clock() >= deadline:
                    return _failed(spec, f"not restarted: {decided.reason}")
                pause(min(2.0, max(0.1, deadline - clock())))
                decided = plan(spec, record, recent=False)
            if decided.action == "conflict" and not fresh:
                return _failed(spec, decided.reason, action="conflict")
            sid = None if fresh else decided.sid
            again = Plan("relaunch", "restarted", decided.pid, sid)
            done = _launch(spec, record, again, None)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if not done.ok:
            return done
        steps = (f"stopped tmux session {spec.session!r}", f"launched: {done.reason}")
        return Outcome("relaunch", done.reason, done.record, launched=True, steps=steps)

    def session_of(self, spec: CodexWorker, record: Record) -> str | None:
        return _recorded(spec, record)

    def doctor(self, specs: Sequence[CodexWorker]) -> dict[str, Any]:
        """Whether each worker's pane holds Codex, started as declared. Changes nothing."""
        tmux, rows, seen = tmux_ops(), [], set()
        try:
            live = clients()
        except (OSError, subprocess.SubprocessError):
            live = {}
        for spec in specs:
            if spec.session in seen:
                continue
            seen.add(spec.session)
            rows.append(_diagnose(spec, tmux, live))
        # A worker that is merely not running is started by its first hand-over: not a failure.
        broken = [r for r in rows if r["why"] and r["why"] != ["no tmux session"]]
        return {"ok": not broken, "workers": rows}

    def owns(self, record: Record, sid: str) -> bool:
        return bool(sid) and record.get("sid") == sid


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
