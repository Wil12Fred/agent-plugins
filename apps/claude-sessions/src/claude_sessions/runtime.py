"""The Claude worker runtime: deliver to, ensure, inspect, restart a named worker.

Plugged in by an entry point, whose port it satisfies structurally;
nothing here knows who calls it. ``record`` is ``{"sid": …, "tmux": …, "proc": …}`` (``tmux`` and
``proc`` only for a tmux worker): the caller persists it per worker name and hands it back.
``proc`` is the process launched, which is what the worker *is*: its session id changes when
somebody types ``/clear``.

One hand-over at a time per worker is the caller's job: two prompts arriving together must
not start two workers.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from opscore.errors import ConfigError
from opscore.said import Said, said
from terminals import Tmux

from claude_sessions import (
    archive,
    cleanenv,
    config,
    delivery,
    messages,
    noted,
    paths,
    structured,
    switch,
    tmuxworker,
    worker,
    workerspec,
)
from claude_sessions import (
    backend as backend_module,
)
from claude_sessions import doctor as doctor_module
from claude_sessions import restart as restart_module
from claude_sessions import sessions as claude
from claude_sessions.workerspec import ClaudeWorker

Record = Mapping[str, Any]
Emit = Callable[[str, Mapping[str, Any]], None]


@dataclass(frozen=True)
class Outcome:
    """What happened, or would: the port's own shape, field for field."""

    action: str
    """inject | launch | relaunch | wake | new | busy | conflict | error | idle"""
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


HEADLESS_ONLY = "a headless worker answers keyed messages only, one `claude -p` each"


def _keyed_record(record: Record, sid: str) -> dict[str, Any]:
    """A keyed session's record: its current session and every session it has had."""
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


# --- seams ------------------------------------------------------------------
def tmux_ops() -> Tmux:
    """The tmux operations in use (a seam: tests replace it)."""
    return cleanenv.worker_tmux()


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    # ``claude --bg`` returns as soon as the session is started; the limit only bounds a hang.
    return subprocess.run(
        command,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=config.get("launch_timeout"),
        stdin=subprocess.DEVNULL,
        check=False,
    )


def tmux_session_id(name: str, *, wait: float | None = None) -> str | None:
    """Return the Claude session id running in ``name``'s tmux pane.

    Claude can create a new session id when an interactive ``--resume`` is relaunched with
    changed startup flags. The requested id is therefore not authoritative; the pane pid
    and Claude's live session listing are. A short wait covers Claude's startup race while
    keeping a failed launch non-blocking after the deadline.
    """
    limit = config.get("discovery_wait") if wait is None else wait
    try:
        pid = tmux_ops().pane_pid(name)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return None
    if not pid:
        return None
    deadline = time.monotonic() + max(0.0, limit)
    while True:
        try:
            agents = claude.agents()
        except (OSError, subprocess.SubprocessError):
            agents = []
        for agent in agents:
            if agent.get("kind") == "interactive" and agent.get("pid") == pid:
                sid = str(agent.get("sessionId") or "").strip()
                if sid:
                    return sid
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.2)


# --- records ----------------------------------------------------------------
def tmux_record(sid: str, name: str, proc: str | None = None) -> dict[str, Any]:
    return {"sid": sid, "tmux": name, **({"proc": proc} if proc else {})}


def _pane_process(name: str) -> str | None:
    try:
        return tmuxworker.process_id(tmux_ops().pane_pid(name))
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return None


def _recorded(spec: ClaudeWorker, record: Record) -> str | None:
    """The recorded session, if it was recorded for *this* tmux session."""
    if record.get("tmux") != spec.session:
        return None
    return str(record.get("sid") or "") or None


def _changed(new: Record | None, old: Record) -> Record | None:
    return new if new is not None and dict(new) != dict(old) else None


# --- advice -----------------------------------------------------------------
def failure_advice(spec: ClaudeWorker, why: str) -> Said:
    """What to do about ``why`` — the advice must match the cause, or it misleads."""
    if why.startswith("backend "):
        return Said(
            "start the local model server, or move this worker to `claude-code`, and try again",
            "claude.advice_backend",
        )
    return said(
        "look at `tmux attach -t {session}` and at the service's log; if it does not recover, "
        "restart it with the session manager's `worker restart`",
        "claude.advice_worker",
        session=spec.session,
    )


def _failed(spec: ClaudeWorker, why: str, *, action: str = "error", **more: Any) -> Outcome:
    return Outcome(action, why, advice=failure_advice(spec, why), **more)


# --- tmux -------------------------------------------------------------------
def _decide_tmux(spec: ClaudeWorker, record: Record, *, recent: bool) -> tmuxworker.Plan:
    agents = claude.agents()
    recorded = _recorded(spec, record)
    decision = tmuxworker.plan(
        spec,
        agents,
        recorded=recorded,
        proc=str(record.get("proc") or "") or None,
        just_launched=recent,
        tmux=tmux_ops(),
    )
    if decision.action == "inject" and decision.pid:
        sid = decision.session or recorded or ""
        asked = tmuxworker.waiting(decision.pid, sid, agents)
        if asked:
            return replace(
                decision,
                action="busy",
                needs="dialog",
                reason=f"tmux session {spec.session!r} has a dialog open ({asked}): "
                "nothing is typed into it",
            )
    return decision


def _adopted(spec: ClaudeWorker, record: Record, decision: tmuxworker.Plan) -> Record | None:
    """The worker continued in a new session id; follow it so the next plan and any
    ``--resume`` use the conversation that is actually live. A verified process is remembered
    too: it is how the next ``/clear`` is followed."""
    sid = decision.session or _recorded(spec, record)
    if not sid or not (decision.session or decision.proc):
        return None
    return tmux_record(sid, spec.session, decision.proc or record.get("proc"))


def _busy(spec: ClaudeWorker, decision: tmuxworker.Plan, **more: Any) -> Outcome:
    advice = ""
    if decision.needs == "dialog":
        advice = said(
            "answer the dialog open in `tmux attach -t {session}`",
            "claude.advice_dialog",
            session=spec.session,
        )
    elif decision.needs == "view":
        advice = said(
            "open the worker in `tmux attach -t {session}` (Enter on it)",
            "claude.advice_view",
            session=spec.session,
        )
    return Outcome("busy", decision.reason, advice=advice, **more)


def _launch_tmux(
    spec: ClaudeWorker, resume: str | None, prompt: str | None
) -> tuple[bool, str, Record | None]:
    argv, sid = tmuxworker.command(spec, resume=resume, prompt=prompt)
    ok, info = tmux_ops().launch(spec.session, str(spec.cwd), argv)
    if not ok:
        return False, info or f"session {sid}", None
    actual = tmux_session_id(spec.session) or sid
    return (
        True,
        info or f"session {actual}",
        tmux_record(actual, spec.session, _pane_process(spec.session)),
    )


def _namesakes(spec: ClaudeWorker, pids: tuple[int, ...], which: str) -> tuple[str, ...]:
    if not pids:
        return ()
    listed = ", ".join(map(str, pids))
    return (
        f"worker {spec.session!r}: {which}interactive session(s) with the same name "
        f"(pid {listed}) are never used",
    )


def _deliver_tmux(spec: ClaudeWorker, record: Record, prompt: str, *, recent: bool) -> Outcome:
    """The tmux worker: inject when it is ours and in mode, else (re)launch carrying it."""
    adopted: Record | None = None
    warnings: tuple[str, ...] = ()
    try:
        decision = _decide_tmux(spec, record, recent=recent)
        adopted = _changed(_adopted(spec, record, decision), record)
        warnings = _namesakes(spec, decision.namesakes, "other ")
        if decision.action == "busy":
            return _busy(spec, decision, record=adopted, warnings=warnings)
        if decision.action == "conflict":
            return _failed(
                spec, decision.reason, action="conflict", record=adopted, warnings=warnings
            )
        if decision.action == "inject" and decision.pid:
            ok, info = claude.send_live(decision.pid, prompt)
            new, launched = adopted, False
        else:
            if decision.action == "relaunch":
                tmux_ops().kill(spec.session)
            ok, info, made = _launch_tmux(spec, decision.resume, prompt)
            new, launched = made or adopted, ok
    except (OSError, subprocess.SubprocessError) as exc:
        return _failed(spec, f"tmux worker failed: {exc}", record=adopted, warnings=warnings)
    new = _changed(new, record)
    if not ok:
        why = f"{decision.action} failed: {info}"
        return _failed(spec, why, record=new, warnings=warnings)
    return Outcome(
        decision.action, f"{decision.reason} ({info})", new, launched=launched, warnings=warnings
    )


# --- background -------------------------------------------------------------
def _decide_background(spec: ClaudeWorker, record: Record, *, recent: bool) -> worker.Plan:
    return worker.plan(
        spec,
        claude.agents(),
        remembered=str(record.get("sid") or "") or None,
        just_launched=recent,
    )


def _deliver_background(
    spec: ClaudeWorker, record: Record, prompt: str, *, recent: bool
) -> Outcome:
    decision = _decide_background(spec, record, recent=recent)
    seen = {"sid": decision.worker.session_id} if decision.worker is not None else None
    new = _changed(seen, record)
    warnings = _namesakes(spec, decision.namesakes, "")
    if decision.action == "busy":
        return Outcome("busy", decision.reason, new, warnings=warnings)
    try:
        if decision.stop:
            _run([claude.CLAUDE_BIN, "stop", decision.stop], spec.cwd)
        result = _run(decision.command(spec, prompt), spec.cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _failed(spec, f"background launch failed: {exc}", record=new, warnings=warnings)
    if result.returncode != 0:
        why = f"claude --bg exited {result.returncode}: {(result.stderr or result.stdout)[:200]}"
        return _failed(spec, why.strip(), record=new, warnings=warnings)
    return Outcome(decision.action, decision.reason, new, launched=True, warnings=warnings)


# --- restart ----------------------------------------------------------------
def _type(name: str, text: str) -> None:
    for keys in (["-l", text], ["Enter"]):
        subprocess.run(["tmux", "send-keys", "-t", f"={name}:", *keys], check=False, timeout=10)


def _stop(sid: str) -> bool:
    agent = next((a for a in claude.agents() if a.get("sessionId") == sid), {})
    ref = str(agent.get("id") or sid)
    result = subprocess.run(
        [claude.CLAUDE_BIN, "stop", ref], capture_output=True, check=False, timeout=60
    )  # it prints "stopped …", which would break a caller's JSON on stdout
    if result.returncode == 0:
        return True
    # Claude Code can lose the background-session index immediately after
    # /exit while the worker process is still alive. Kill only the exact
    # PID reported for this SID, never a name match or an entire daemon.
    pid = agent.get("pid")
    if isinstance(pid, int) and pid > 1:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError:
            return False
        return True
    return False


def restart_ops() -> restart_module.Ops:
    """Everything a restart does to the machine (a seam: tests replace it)."""
    return restart_module.Ops(
        tmux=tmux_ops(),
        agents=claude.agents,
        stop=_stop,
        send=_type,
        command=lambda spec, sid: tmuxworker.command(spec, resume=sid, prompt=None)[0],
    )


# --- the runtime ------------------------------------------------------------

KEY_PLACEHOLDER = "{key}"
"""In a keyed profile's ``mcp_config``, the key of the session the turn is for: the server is
started for that one key (a learner's tutor: ``study-tutor mcp --learner {key}``)."""
KEY_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


@contextlib.contextmanager
def keyed_mcp_config(spec: ClaudeWorker, key: str) -> Iterator[list[str]]:
    """``spec.headless_flags()``, with ``--mcp-config`` naming a copy of the file whose
    :data:`KEY_PLACEHOLDER` is ``key``, private (0600) and removed when the turn ends. A file
    without the placeholder is passed as it is; one with it and no usable key refuses, rather
    than starting a server for the key ``{key}`` (which answers nothing and closes)."""
    flags = spec.headless_flags()
    text = spec.mcp_config.read_text(encoding="utf-8") if spec.mcp_config else ""
    if KEY_PLACEHOLDER not in text:
        yield flags
        return
    if not KEY_SHAPE.match(key):
        raise ConfigError(
            f"{spec.mcp_config}: names {KEY_PLACEHOLDER} but the turn has no key",
            detail="only a keyed session's turn can start a server for its key",
        )
    handle, name = tempfile.mkstemp(prefix="mcp-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text.replace(KEY_PLACEHOLDER, json.dumps(key)[1:-1]))
        at = flags.index("--mcp-config")
        yield [*flags[: at + 1], name, *flags[at + 2 :]]
    finally:
        Path(name).unlink(missing_ok=True)


class ClaudeRuntime:
    """The worker port, for Claude Code sessions."""

    key = "claude"
    forward_hint = "SendMessage"
    """The tool a worker passes a message to one of its own sub-agents with."""
    texts = {"es": messages.ES}
    """Its sentences in other languages, by the code they carry."""

    def __init__(self) -> None:
        self._windows: dict[str, int] = {}
        """The last ``context_window`` a turn reported, by the ``--model`` it ran with (the
        client says it only in a turn's result: :mod:`claude_sessions.structured`)."""

    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[ClaudeWorker, list[str]]:
        return workerspec.parse(raw, where)

    def keys(self) -> frozenset[str]:
        return workerspec.KEYS

    def summary(self, spec: ClaudeWorker) -> dict[str, Any]:
        return spec.summary()

    def same(self, one: ClaudeWorker, other: ClaudeWorker) -> bool:
        return one.same(other)

    def deliver(self, spec: ClaudeWorker, record: Record, prompt: str, *, recent: bool) -> Outcome:
        """Hand ``prompt`` to the worker, starting or relaunching it in its mode if needed.

        ``busy`` = keep the prompt and offer it again; nothing was typed.
        """
        if spec.terminal == "tmux":
            return _deliver_tmux(spec, record, prompt, recent=recent)
        if spec.terminal == workerspec.HEADLESS:
            return Outcome("error", HEADLESS_ONLY, advice="give its profile keyed = true")
        return _deliver_background(spec, record, prompt, recent=recent)

    def ensure(self, spec: ClaudeWorker, record: Record, *, recent: bool) -> Outcome:
        """Launch a tmux worker that is not running (resuming its recorded session), or whose
        pane has nothing behind it. A running one in the wrong mode is left to the first
        hand-over to relaunch (``idle``); one that cannot be used is reported now: it used to
        be a log line only, and the first notice came eight hours later, with the alert
        nobody received. A background worker is started by its first hand-over."""
        if spec.terminal == workerspec.HEADLESS:
            return Outcome("idle", "headless worker: nothing runs between turns")
        if spec.terminal != "tmux":
            return Outcome("idle", "background worker: started by its first delivery")
        adopted: Record | None = None
        try:
            decision = _decide_tmux(spec, record, recent=recent)
            adopted = _changed(_adopted(spec, record, decision), record)
            if decision.action == "launch" or decision.dead:
                if decision.dead:
                    tmux_ops().kill(spec.session)
                ok, info, made = _launch_tmux(spec, decision.resume, None)
                why = f"{decision.reason} ({info})"
                if not ok:
                    return _failed(spec, why, record=adopted)
                return Outcome("launch", why, _changed(made, record), launched=True)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}", record=adopted)
        if decision.action == "conflict":
            return _failed(spec, decision.reason, action="conflict", record=adopted)
        if decision.action == "busy":
            return _busy(spec, decision, record=adopted)
        return Outcome(
            "idle", f"running: next delivery would {decision.action} — {decision.reason}", adopted
        )

    def inspect(self, spec: ClaudeWorker, record: Record) -> Outcome:
        """What the next delivery would do. Changes nothing, so it returns no record."""
        if spec.terminal == workerspec.HEADLESS:
            return Outcome("idle", "headless worker: nothing runs between turns")
        if spec.terminal != "tmux":
            found = _decide_background(spec, record, recent=False)
            return Outcome(
                found.action, found.reason, warnings=_namesakes(spec, found.namesakes, "")
            )
        try:
            decision = _decide_tmux(spec, record, recent=False)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        warnings = _namesakes(spec, decision.namesakes, "other ")
        if decision.action == "busy":
            return _busy(spec, decision, warnings=warnings)
        if decision.action == "conflict":
            return _failed(spec, decision.reason, action="conflict", warnings=warnings)
        return Outcome(decision.action, decision.reason, warnings=warnings)

    def live(self, spec: ClaudeWorker, record: Record) -> bool:
        """Whether this runtime has a process in the named tmux session."""
        if spec.terminal != "tmux":
            return False
        decision = _decide_tmux(spec, record, recent=False)
        return bool(decision.pid) or decision.action in {"inject", "busy", "conflict"}

    restarts_fresh = True
    """:meth:`restart` takes ``fresh``."""

    def restart(
        self, spec: ClaudeWorker, record: Record, *, wait: float, fresh: bool = False
    ) -> Outcome:
        """Restart a tmux worker on its recorded session: wait idle, stop, relaunch, verify.

        Its conversation continues (same session id, same flags), or a new one starts when
        ``fresh``. Refuses while the worker is
        mid-turn or a subagent runs, unless ``wait`` gives it time to finish.
        """
        if spec.terminal != "tmux":
            return Outcome("error", f"{spec.session!r} is not a tmux worker")
        sid = _recorded(spec, record)
        if not sid:
            return Outcome("error", f"no recorded session for worker {spec.session!r}")
        try:
            sid = _decide_tmux(spec, record, recent=False).session or sid
            result = restart_module.restart(spec, sid, restart_ops(), wait_idle=wait, fresh=fresh)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(spec, f"tmux worker failed: {exc}")
        steps = tuple(result.steps)
        if not result.ok:
            return _failed(spec, result.error, steps=steps)
        actual = tmux_session_id(spec.session) or result.session or sid
        proc = _pane_process(spec.session)
        new = _changed(tmux_record(actual, spec.session, proc), record)
        return Outcome("relaunch", f"restarted session {actual}", new, launched=True, steps=steps)

    def restartable(self, spec: ClaudeWorker) -> bool:
        """Only a tmux worker is: a background one is relaunched by its next delivery."""
        return spec.terminal == "tmux"

    def session_of(self, spec: ClaudeWorker, record: Record) -> str | None:
        """The session recorded for this worker, when the record is about this worker."""
        if spec.terminal == "tmux":
            return _recorded(spec, record)
        return str(record.get("sid") or "") or None

    def doctor(self, specs: Sequence[ClaudeWorker]) -> dict[str, Any]:
        """Whether any tmux worker is linked to another Claude session. Changes nothing."""
        return doctor_module.diagnose(specs, tmux_ops(), claude.agents())

    def owns(self, record: Record, sid: str) -> bool:
        return bool(sid) and record.get("sid") == sid

    def switch(self, spec: ClaudeWorker, record: Record, transcript: str) -> Record | None:
        """Make an earlier session of this key current again: the next turn ``--resume``s it.
        ``None`` when the key never had it (one key cannot reach another's conversation).
        ``""``: no current one, so the next message starts a new session."""
        known = [str(t) for t in record.get("transcripts") or []]
        if not transcript:
            return {"transcripts": known}
        if transcript not in known and transcript != record.get("sid"):
            return None
        return _keyed_record({**record, "transcripts": known}, transcript)

    def forget(self, spec: ClaudeWorker, record: Record) -> None:
        """Delete every conversation the key had, for good. Raises when one could not be."""
        for sid in {str(record.get("sid") or ""), *map(str, record.get("transcripts") or [])}:
            if sid:
                archive.delete(noted.session_id(sid))

    def note(
        self,
        ident: str,
        cwd: Path,
        model: str,
        messages: Sequence[Mapping[str, str]],
        usage: Mapping[str, Any] | None = None,
    ) -> str:
        """Keep a conversation another engine holds (:mod:`claude_sessions.noted`)."""
        return noted.note(ident, cwd, model, messages, usage)

    def converse(self, spec: ClaudeWorker, record: Record, exchange: Any, emit: Emit) -> Answer:
        """One keyed message: a new headless session (its id chosen here, so it is known at
        once), or ``--resume`` of the recorded one; the answer the result's
        ``structured_output``, absent = ``schema_mismatch``. Nothing stays running."""
        if spec.terminal != workerspec.HEADLESS:
            return Answer(error="invalid_request", message=HEADLESS_ONLY)
        sid = str(record.get("sid") or "")
        fresh = "" if sid else str(uuid.uuid4())
        effort = str(getattr(exchange, "effort", "") or "")
        if effort not in switch.efforts_of(spec.model or ""):
            effort = ""  # a level the model does not take: the client's own instead
        with keyed_mcp_config(spec, str(getattr(exchange, "key", "") or "")) as flags:
            # How long it thinks on this turn (2027-01-01); "": the client's own.
            flags = [*flags, "--effort", effort] if effort else flags
            return self._converse(spec, record, exchange, emit, sid, fresh, flags)

    def _converse(
        self,
        spec: ClaudeWorker,
        record: Record,
        exchange: Any,
        emit: Emit,
        sid: str,
        fresh: str,
        flags: list[str],
    ) -> Answer:
        command = delivery.structured_command(
            content(exchange.text, exchange.context, None if sid else exchange.history),
            json.dumps(exchange.schema, separators=(",", ":"), ensure_ascii=False),
            flags=flags,
            resume=sid,
            session_id=fresh,
        )

        # Only a turn on the vendor's own backend teaches a model's window: an empty
        # backend means the configured one, which may run another model (whose window
        # is that setup's, not this alias's); an explicit "claude-code" counts.
        vendor = spec.backend == backend_module.CLAUDE_CODE or (
            not spec.backend and _configured_backend() == backend_module.CLAUDE_CODE
        )

        def said(name: str, data: Mapping[str, Any]) -> None:
            window = data.get("context_window") if name == "usage" else None
            if isinstance(window, int) and spec.model and vendor:
                self._windows[spec.model] = window
            emit(name, data)

        try:
            lines = delivery.stream_headless(
                command, spec.cwd, via=spec.backend, model=spec.model or ""
            )
            found, result = structured.relay(
                lines, said, resumed=bool(sid), session_id=sid or fresh
            )
        except Exception as exc:  # noqa: BLE001 - a backend that will not configure is an answer
            return Answer(error="upstream", message=str(exc), session_id=sid, resumed=bool(sid))
        kept = _keyed_record(record, found) if found else dict(record)
        answer = functools.partial(Answer, record=kept, session_id=found, resumed=bool(sid))
        if not result or result.get("is_error"):
            why = str(result.get("result") or "") if result else "no result"
            return answer(error="upstream", message=why)
        output = result.get("structured_output")
        if not isinstance(output, dict):
            return answer(
                error="schema_mismatch",
                message="the answer carried no structured output",
                retryable=True,
                text=str(result.get("result") or ""),
            )
        return answer(output=output, text=str(result.get("result") or ""), stop_reason="end")

    model_key = "model"
    """The launch key a model of :meth:`models` is given in (a headless worker's)."""

    def models(self, keys: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """The model aliases the client documents (``claude --model <alias>``; it resolves
        each to that family's current model), available when the client is installed. The
        client has no command that lists the models an account may use. ``context_window``:
        the last one a turn on that alias reported (on the vendor's backend), ``None`` before
        one has run - the client says it only in a turn's result. ``category``: who answers
        on the backend in use, left out for ``gateway:<profile>``, which serves several."""
        found = shutil.which(paths.CLAUDE_BIN) is not None
        reason = "" if found else f"{paths.CLAUDE_BIN} is not installed"
        category = CATEGORIES.get(str((keys or {}).get("backend") or _configured_backend()))
        return [
            {
                "id": alias,
                "label": label,
                "available": found,
                "reason": reason,
                "context_window": self._windows.get(alias),
                "efforts": list(switch.efforts_of(alias)),
                **({"category": category} if category else {}),
            }
            for alias, label in MODEL_ALIASES
        ]


MODEL_ALIASES = (
    ("sonnet", "Sonnet (latest)"),
    ("opus", "Opus (latest)"),
    ("haiku", "Haiku (latest)"),
)
"""The aliases ``claude --model`` documents for a model family."""

CATEGORIES = {"claude-code": "Claude", "ollama": "Ollama (Local GPU)"}
"""The group a person picks a model from, by the backend that answers."""

RUNTIME = ClaudeRuntime()


def _configured_backend() -> str:
    """The configured backend's name, or "" when it cannot be read (never a guess)."""
    try:
        return backend_module.current().name
    except Exception:  # noqa: BLE001 - a bad configuration must not fail an answered turn
        return ""
