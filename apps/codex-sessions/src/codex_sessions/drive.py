"""Giving a Codex session an instruction and getting its answer.

* Resuming needs ``codex exec resume --all <sid> <prompt>`` run from the session's own
  ``cwd``; creating one needs ``codex exec --json`` so the new thread id can be parsed back
  out of the event stream (``thread.started``).
* A prompt always follows ``--``: without it one that is a subcommand's name (``review``) or
  starts with a dash is an instruction to the CLI instead of to the model.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import terminals
from opscore.errors import BridgeError, NotFoundError
from opscore.said import Said, said

from codex_sessions import config, structured
from codex_sessions.processes import held_pid, live_pid
from codex_sessions.transcripts import CodexSession, describe, find_session, last_turn, progress

NOT_FOUND, FAILED, REFUSED, UNFINISHED = 2, 3, 7, 8
"""Exit codes. ``UNFINISHED``: no answer in time, which does not mean it did not happen."""


def classify_issue(text: str) -> str | None:
    """What a known Codex failure means, and what fixes it."""
    lowered = (text or "").lower()
    if "not authenticated" in lowered or ("login" in lowered and "codex" in lowered):
        return Said(
            "Codex is not logged in. Run `codex login` on this machine and try again.",
            "codex.login",
        )
    if "session not found" in lowered or "no session" in lowered:
        return Said("Codex could not find or resume that session.", "codex.no_resume")
    return None


def _command(*arguments: str, prompt: list[str]) -> list[str]:
    now = config.current()
    # Extra arguments belong to ``exec``: ``exec resume`` does not know most of them.
    return [now.binary, "exec", *now.exec_args, *arguments, "--", *prompt]


def _model(name: str, effort: str = "") -> list[str]:
    chosen = ["--model", name] if name else []
    return [*chosen, *(["-c", f'model_reasoning_effort="{effort}"'] if effort else [])]


def _execute(command: list[str], cwd: Path, timeout: float) -> tuple[int, str, str]:
    """``(code, stdout, stderr)``; a code of ours comes with the reason in stderr."""
    if not shutil.which(command[0]):
        return FAILED, "", f"[error] codex program {command[0]!r} not found"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env=_environment(),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return UNFINISHED, "", f"[error] codex timed out ({timeout:g}s)"
    # Its own codes are not ours: one of them must not read as "not found" or "unfinished".
    return int(result.returncode != 0), result.stdout or "", result.stderr or ""


def _environment() -> dict[str, str]:
    """Codex must look for the session where we found it."""
    home = config.current().home
    if home == Path(config.DEFAULT_HOME).expanduser():
        return structured.environment()
    return {**structured.environment(), "CODEX_HOME": str(home)}


def _explain(code: int, output: str) -> str:
    """A known failure in words. Only a failure: an answer may well mention logging in."""
    return (classify_issue(output) if code else None) or output


def _reason(stderr: str) -> str:
    """Why a run failed: its last ``ERROR:`` line. Before it come warnings and the prompt itself,
    which read as an answer; with no such line, all that was printed."""
    errors = [line for line in stderr.splitlines() if line.startswith("ERROR: ")]
    return f"[error] {errors[-1].removeprefix('ERROR: ')}" if errors else stderr.strip()


def resume(
    session: CodexSession,
    instruction: str,
    *,
    timeout: float | None = None,
    dry_run: bool = False,
    suffix: str = "",
    model: str = "",
    effort: str = "",
) -> tuple[int, str]:
    """Run ``codex exec resume --all <sid> <prompt>`` from the session's own directory."""
    prompt = instruction.strip() + suffix
    command = _command("resume", "--all", *_model(model, effort), prompt=[session.sid, prompt])
    cwd = Path(session.cwd).expanduser() if session.cwd else Path.cwd()
    if not cwd.is_dir():
        cwd = Path.cwd()
    if dry_run:
        return 0, f'DRY-RUN: {" ".join(command[:-1])} "{prompt}" (cwd={cwd})'
    limit = config.current().timeout if timeout is None else timeout
    code, out, err = _execute(command, cwd, limit)
    return code, _explain(code, out.strip() or _reason(err) or "(no output)")


def parse_exec_json(stdout: str, stderr: str) -> tuple[str | None, str]:
    """Pull ``(thread_id, final message)`` out of a ``codex exec --json`` event stream.

    A turn that failed (no credits, say) tells why in ``turn.failed`` and nowhere else: stderr
    then holds only start-up warnings, which were once passed on as the answer (2026-12-16).
    """
    thread_id: str | None = None
    final = ""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "thread.started":
            thread_id = event.get("thread_id") or thread_id
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if event.get("type") == "item.completed" and item.get("type") == "agent_message":
            final = item.get("text") or final
        if event.get("type") == "turn.failed":
            error = event.get("error") if isinstance(event.get("error"), dict) else {}
            final = f"[error] {error.get('message') or 'the turn failed'}"
    return thread_id, (final.strip() or stderr.strip() or stdout.strip() or "(no output)")


def wait_for_answer(
    session: CodexSession, before: str, *, timeout: float, interval: float | None = None
) -> str | None:
    """The answer of a turn started after ``before`` (a ``last_turn`` timestamp), or ``None``.

    Any new assistant text used to count as the answer, so Codex's first progress note ("I'll
    start by…") was passed on as the reply while it kept working (2026-12-02). Only
    ``task_complete`` ends a turn.
    """
    pause = config.current().poll if interval is None else interval
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(pause)
        state, stamp, answer = last_turn(session.path)
        if state == "done" and stamp > before:
            return answer or Said(
                "(the session finished without a final message)", "codex.no_final"
            )
    return None


def wait_for_turn(
    session: CodexSession,
    before: str,
    *,
    timeout: float | None = None,
    interval: float | None = None,
) -> str:
    """:func:`wait_for_answer`; on timeout it says so instead of passing off an older answer."""
    limit = config.current().wait if timeout is None else timeout
    answer = wait_for_answer(session, before, timeout=limit, interval=interval)
    return still_working(session, limit) if answer is None else answer


def _clock(stamp: str) -> str:
    """``stamp`` as a local time of day; today is understood."""
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return "?"
    return when.astimezone().strftime("%H:%M")


def latest(session: CodexSession) -> str:
    """The session's last message: while a turn runs, what it last said, marked as such."""
    stamp, text = progress(session.path)
    if text:
        return said(
            "⏳ Codex is still working. Last progress ({when}):\n{note}",
            "codex.progress",
            when=_clock(stamp),
            note=text,
        )
    return session.last_response or Said("(that session has no answer yet)", "codex.no_answer")


def still_working(session: CodexSession, waited: float) -> str:
    stamp, text = progress(session.path)
    if text:
        return said(
            "⏳ Codex is still working after {waited:g}s. Last progress ({when}):\n{note}\n\n"
            "Ask for the last answer of `{short}` when it finishes.",
            "codex.still_working_progress",
            waited=waited,
            minutes=int(waited // 60),
            when=_clock(stamp),
            note=text,
            short=session.sid[:8],
        )
    return said(
        "⏳ Codex is still working after {waited:g}s. Ask for the last answer of "
        "`{short}` when it finishes.",
        "codex.still_working",
        waited=waited,
        minutes=int(waited // 60),
        short=session.sid[:8],
    )


COMPOSER = "›"
"""Codex draws its input line (and past prompts) with this marker; the last one is live."""


def unsent(screen: str, message: str) -> bool:
    """True while ``message`` still sits, unsent, in the Codex composer on ``screen``."""
    lines = [line.strip() for line in screen.splitlines() if line.lstrip().startswith(COMPOSER)]
    if not lines:
        return False
    composer = lines[-1][len(COMPOSER) :].strip()
    return "[Pasted Content" in composer or (bool(message) and composer.startswith(message[:30]))


def send_live(pid: int, message: str, *, dry_run: bool = False) -> tuple[bool, str]:
    """Type ``message`` into the terminal running ``pid`` and check Codex took it."""
    return terminals.send(pid, message, unsent=unsent, dry_run=dry_run)


def dispatch(
    sid: str,
    instruction: str,
    *,
    wait_timeout: float | None = None,
    suffix: str = "",
    model: str = "",
    effort: str = "",
) -> tuple[int, str]:
    """Route an instruction to a session: ``(exit code, text)``.

    * open in a terminal -> typed into it: that client holds the thread, so ``codex exec
      resume`` would fail with "thread-store conflict";
    * otherwise -> ``codex exec resume``;
    * bare id -> the last response, running nothing.
    """
    try:
        session = find_session(sid)
    except BridgeError as exc:
        return (NOT_FOUND if isinstance(exc, NotFoundError) else REFUSED), describe(exc)
    if not instruction:
        return 0, latest(session)
    pid = live_pid(session)
    if not pid:
        held = held_pid(session)
        if held:
            return UNFINISHED, said(
                "Codex is busy in a non-terminal process; wait for it to finish.",
                "codex.busy",
            )
        return resume(session, instruction, suffix=suffix, model=model, effort=effort)
    _, before, _ = last_turn(session.path)
    ok, info = send_live(pid, instruction)
    if not ok:
        return FAILED, said(
            "Could not type into the live Codex session: {info}", "codex.not_typed", info=info
        )
    wait = config.current().wait if wait_timeout is None else wait_timeout
    answer = wait_for_answer(session, before, timeout=wait)
    return (UNFINISHED, still_working(session, wait)) if answer is None else (0, answer)


def create_session(
    prompt: str,
    cwd: Path,
    *,
    timeout: float | None = None,
    dry_run: bool = False,
    suffix: str = "",
    model: str = "",
    effort: str = "",
) -> tuple[int, str | None, str]:
    """Start a new Codex session; returns ``(exit_code, thread_id, answer)``."""
    final_prompt = prompt.strip() + suffix
    command = _command("--json", *_model(model, effort), prompt=[final_prompt])
    if dry_run:
        return 0, None, f'DRY-RUN: {" ".join(command[:-1])} "{final_prompt}" (cwd={cwd})'
    limit = config.current().timeout if timeout is None else timeout
    code, out, err = _execute(command, cwd, limit)
    thread_id, output = parse_exec_json(out, err)
    return code, thread_id, _explain(code, output)
