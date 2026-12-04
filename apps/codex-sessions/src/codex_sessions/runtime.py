"""The Codex worker runtime: deliver to, ensure, inspect, restart a named worker.

Plugged in by an entry point, whose port it satisfies structurally; nothing here knows who
calls it. The worker is an interactive ``codex`` in a detached tmux session named after it.

``record`` is ``{"sid": …, "tmux": …, "proc": …}``: the caller persists it per worker name and
hands it back. ``sid`` is the Codex thread, kept so a worker that died is resumed on the same
conversation; ``proc`` is which process was launched (a reused pid is another process).

What was measured (0.174.0) and is relied on here:

* a fresh ``codex`` writes no transcript until its first message, so a worker launched without
  one has no thread yet; it is adopted once the transcript appears;
* the pane's process *is* Codex (``env`` execs it), and :mod:`codex_sessions.processes`
  pairs it with its thread;
* a message typed into the composer and Enter starts a turn; ``codex resume <sid> -- <prompt>``
  continues the same thread with a new turn.

One hand-over at a time per worker is the caller's job.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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
    home = config.current().home
    given = {"CODEX_HOME": str(home)} if home != Path(config.DEFAULT_HOME).expanduser() else {}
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


def running(sid: str) -> bool:
    """True while a turn of ``sid`` has not ended."""
    path = transcripts.transcript_of(sid)
    found = transcripts.turn(path, "") if path else None
    return bool(found and found.running)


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


# --- the decision ------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    """What the next hand-over would do, and what it is based on."""

    action: str
    """inject | launch | relaunch | busy | conflict"""
    reason: str
    pid: int | None = None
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


def _is_codex(argv: Sequence[str]) -> bool:
    names = processes.NAMES | {Path(config.current().binary).name}
    return bool(argv) and Path(argv[0]).name in names


def _ready(screen: str) -> bool:
    """Codex draws its composer once it can take a message; a dialog or the splash hides it."""
    return any(line.lstrip().startswith(drive.COMPOSER) for line in screen.splitlines())


def plan(spec: CodexWorker, record: Record, *, recent: bool) -> Plan:
    """Decide; changes nothing."""
    tmux, recorded = tmux_ops(), _recorded(spec, record)
    live = clients()
    if not tmux.exists(spec.session):
        elsewhere = live.get(recorded) if recorded else None
        if elsewhere:
            return Plan(
                "conflict",
                f"thread {recorded} is open in another Codex (pid {elsewhere}); "
                "a second one cannot resume it",
                sid=recorded,
            )
        how = f"resuming thread {recorded}" if recorded else "with a new thread"
        return Plan(
            "launch", f"tmux session {spec.session!r} is not running: launch {how}", sid=recorded
        )
    pid = tmux.pane_pid(spec.session)
    argv = command_line(pid) if pid else []
    if not pid or not _is_codex(argv):
        if recent:
            # Measured: right after the launch the pane runs Codex's launcher, not Codex yet.
            return Plan("busy", "Codex is still starting", pid, recorded)
        return Plan(
            "relaunch", f"tmux session {spec.session!r} has no Codex in it", sid=recorded, dead=True
        )
    mine = next((sid for sid, owner in live.items() if owner == pid), None)
    sid = mine or recorded
    if sid and running(sid):
        return Plan("busy", f"thread {sid} is in the middle of a turn", pid, sid)
    if not _ready(tmux.capture(spec.session)):
        if recent:
            return Plan("busy", "Codex is still starting", pid, sid)
        return Plan(
            "busy",
            "Codex shows no composer (a dialog is open?): nothing is typed",
            pid,
            sid,
            needs="view",
        )
    if not spec.started_with(argv):
        return Plan("relaunch", "it was started with other options than declared", pid, sid)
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


def _launch(spec: CodexWorker, resume: str | None, prompt: str | None) -> tuple[bool, str, Record]:
    tmux = tmux_ops()
    argv = spec.command(config.current().binary, resume=resume, prompt=prompt)
    ok, info = tmux.launch(spec.session, str(spec.cwd), argv)
    pid = tmux.pane_pid(spec.session) if ok else None
    return (
        ok,
        info or f"{'resumed ' + resume if resume else 'new thread'}",
        _record(spec, resume, pid),
    )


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


def _replace(spec: CodexWorker, decided: Plan, prompt: str | None) -> tuple[bool, str, Record]:
    if decided.action == "relaunch":
        tmux_ops().kill(spec.session)
    return _launch(spec, decided.sid, prompt)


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
        """Type ``prompt`` into the idle worker, or (re)launch it carrying the prompt.

        ``busy`` = keep the prompt and offer it again; nothing was typed.
        """
        try:
            decided = plan(spec, record, recent=recent)
            adopted = _adopted(spec, record, decided)
            if decided.action == "busy":
                return _busy(spec, decided, record=adopted)
            if decided.action == "conflict":
                return _failed(spec, decided.reason, action="conflict")
            if decided.action == "inject" and decided.pid:
                ok, info = type_into(decided.pid, prompt)
                new: Record | None = adopted
                launched = False
            else:
                ok, info, made = _replace(spec, decided, prompt)
                new, launched = _changed(made, record), ok
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        if not ok:
            return _failed(spec, f"{decided.action} failed: {info}", record=new)
        return Outcome(decided.action, f"{decided.reason} ({info})", new, launched=launched)

    def ensure(self, spec: CodexWorker, record: Record, *, recent: bool) -> Outcome:
        """Launch a worker that is not running, resuming its thread; report one that is."""
        try:
            decided = plan(spec, record, recent=recent)
            adopted = _adopted(spec, record, decided)
            if decided.action == "launch" or decided.dead:
                ok, info, made = _replace(spec, decided, None)
                why = f"{decided.reason} ({info})"
                if not ok:
                    return _failed(spec, why)
                return Outcome("launch", why, _changed(made, record), launched=True)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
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
        it again on the same thread, or on a new one when ``fresh``."""
        steps: list[str] = []
        try:
            decided = plan(spec, record, recent=False)
            deadline = time.monotonic() + max(0.0, wait)
            while decided.action == "busy" and decided.needs != "view":
                if time.monotonic() >= deadline:
                    return _failed(spec, f"not restarted: {decided.reason}", steps=tuple(steps))
                time.sleep(min(2.0, max(0.1, deadline - time.monotonic())))
                decided = plan(spec, record, recent=False)
            if decided.action == "conflict":
                return _failed(spec, decided.reason, action="conflict")
            if tmux_ops().kill(spec.session):
                steps.append(f"stopped tmux session {spec.session!r}")
            resume = None if fresh else decided.sid
            ok, info, made = _launch(spec, resume, None)
            steps.append(f"launched: {info}")
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}", steps=tuple(steps))
        if not ok:
            return _failed(spec, f"relaunch failed: {info}", steps=tuple(steps))
        return Outcome(
            "relaunch",
            f"restarted ({info})",
            _changed(made, record),
            launched=True,
            steps=tuple(steps),
        )

    def session_of(self, spec: CodexWorker, record: Record) -> str | None:
        return _recorded(spec, record)

    def doctor(self, specs: Sequence[CodexWorker]) -> dict[str, Any]:
        """Whether each worker's pane holds Codex, started as declared. Changes nothing."""
        tmux, rows, seen = tmux_ops(), [], set()
        try:
            live = clients()
        except OSError:
            live = {}
        for spec in specs:
            if spec.session in seen:
                continue
            seen.add(spec.session)
            why: list[str] = []
            pid = tmux.pane_pid(spec.session) if tmux.exists(spec.session) else None
            argv = command_line(pid) if pid else []
            if not tmux.exists(spec.session):
                why.append("no tmux session")
            elif not _is_codex(argv):
                why.append("no Codex in its pane")
            elif not spec.started_with(argv):
                why.append("started with other options than declared")
            rows.append(
                {
                    "session": spec.session,
                    "pane_pid": pid,
                    "thread": next((s for s, p in live.items() if p == pid), None) if pid else None,
                    "why": why,
                }
            )
        # A worker that is merely not running is started by its first hand-over: not a failure.
        broken = [r for r in rows if r["why"] and r["why"] != ["no tmux session"]]
        return {"ok": not broken, "workers": rows}

    def owns(self, record: Record, sid: str) -> bool:
        return bool(sid) and record.get("sid") == sid


RUNTIME = CodexRuntime()
