"""Giving an instruction to a Claude session, and starting new ones.

* ``claude --resume`` is **cwd-scoped**: it must run from the session's own project
  directory, which is read back from the transcript's ``cwd`` field.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import terminals
from opscore.errors import BridgeError, ValidationError
from opscore.said import Said, said

from claude_sessions import archive, backend, cleanenv, config, live, noted, paths, transcripts

NO_OUTPUT = Said("(no output)", "claude.no_output")


def classify_issue(text: str) -> str | None:
    """Turn a known CLI failure into an explanation.

    These three cover almost every "it stopped answering" report:
    a suspended machine dropping the login, the account's session limit, and the
    "No conversation found" that really means "that session is still open".
    """
    body = text or ""
    if "Please run /login" in body or "Invalid authentication credentials" in body:
        return Said(
            "⚠️ The session needs a new login (`/login`): the machine probably slept and the "
            "authentication was dropped. Log in and try again.",
            "claude.login",
        )
    lowered = body.lower()
    if "session limit" in lowered or "hit your session limit" in lowered:
        reset = body.partition("resets")[2].strip()
        if not reset:
            return Said(
                "⚠️ The account's session limit was reached. Try again when it resets.",
                "claude.limit",
            )
        return said(
            "⚠️ The account's session limit was reached (it resets {reset}). "
            "Try again when it resets.",
            "claude.limit_until",
            reset=reset,
        )
    if "No conversation found" in body:
        return Said(
            "⚠️ `claude --resume` could not answer in that session: either it is **open** (an "
            "open session cannot be resumed, it has to be typed into), or it crashed. Open it "
            "again, use another session, or `--fork`.",
            "claude.no_conversation",
        )
    return None


def wait_for_new_response(
    full_sid: str,
    prev: str | None,
    *,
    timeout: float | None = None,
    interval: int = 3,
) -> str:
    """Poll the transcript until a NEW last response appears and the session is idle."""
    deadline = time.time() + (paths.DEFAULT_WAIT if timeout is None else timeout)
    while time.time() < deadline:
        time.sleep(interval)
        current = transcripts.last_response(full_sid)
        if current and current != prev and not live.is_busy(full_sid):
            return current
    return transcripts.last_response(full_sid) or Said(
        "(no new answer: did the session get the instruction?)", "claude.no_new_answer"
    )


def resume(
    full_sid: str,
    instruction: str,
    *,
    fork: bool = False,
    suffix: str = "",
    timeout: int | None = None,
    model: str = "",
    effort: str = "",
) -> tuple[int, str]:
    """Run ``claude --resume <sid> -p <instruction>`` from the session's own project.

    ``--fork-session`` branches a new session id, which is the only way to drive a target
    that is still open in a terminal without injecting into it. ``model`` is for this turn and
    the ones after it; without it the session goes on with its own.
    """
    limit = paths.RESUME_TIMEOUT if timeout is None else timeout
    transcript = transcripts.find_session(full_sid)
    # One on a local model goes on there: resumed without its address and name, Claude Code
    # would send the conversation to the vendor's default model.
    model = model or _local_model(transcript)
    prompt = instruction + suffix
    command = [
        paths.CLAUDE_BIN,
        "--resume",
        full_sid,
        *(["--fork-session"] if fork else []),
        *(["--model", model] if model else []),
        *(["--effort", effort] if effort else []),
        "-p",
        prompt,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=limit,
            cwd=transcripts.session_cwd(transcript),
            stdin=subprocess.DEVNULL,
            env={**os.environ, **_runtime_environment(model, "")},
            check=False,
        )
    except FileNotFoundError:
        return 3, Said("the claude CLI is not on PATH", "claude.not_installed")
    except subprocess.TimeoutExpired:
        return 3, said("claude timed out ({limit}s)", "claude.timed_out", limit=limit)
    out = (result.stdout or "").strip() or (result.stderr or "").strip() or NO_OUTPUT
    issue = classify_issue(out)
    return (0 if issue else result.returncode), (issue or out)


def _local_model(transcript: Path | None) -> str:
    """The model that answered last in a session, when it was one of this machine's."""
    model = noted.held(transcript).model if transcript else ""
    return model if model.lower().startswith("qwen") else ""


def dispatch(
    sid: str,
    instruction: str,
    *,
    wait_timeout: float | None = None,
    fork: bool = False,
    suffix: str = "",
    model: str = "",
    effort: str = "",
) -> tuple[int, str]:
    """Route an instruction to a Claude session and return ``(exit_code, text)``.

    * live session  -> inject into its terminal, then wait for the new answer;
    * closed session -> ``claude --resume`` from the session's project;
    * bare id (empty instruction) -> that session's last response.

    Nothing is posted here, which is what lets a CLI and a conversation share one policy.
    Exit codes: 0 ok · 2 session not found · 3 runtime error.
    """
    transcript = transcripts.find_session(sid)
    if transcript:
        full_sid = transcript.stem
    elif live.live_pid(sid):
        # Open in a terminal and not spoken to yet: Claude writes the transcript with the
        # first message, so a session just started has none. It is typed into all the same.
        full_sid = sid
    else:
        return 2, said("session not found: '{sid}'", "claude.not_found", sid=sid)
    if not instruction:
        return 0, transcripts.last_response(full_sid) or Said(
            "(that session has no answer yet)", "claude.no_answer"
        )

    pid = live.live_pid(full_sid)
    if pid and live.prompt_open(full_sid):
        return 3, live.prompt_is_open()
    if pid:
        previous = transcripts.last_response(full_sid)
        ok, info = live.send_live(pid, instruction)
        if not ok:
            return 3, said(
                "could not type into the live session: {info}", "claude.not_typed", info=info
            )
        answer = wait_for_new_response(full_sid, previous, timeout=wait_timeout)
        return 0, classify_issue(answer) or answer
    return resume(full_sid, instruction, fork=fork, suffix=suffix, model=model, effort=effort)


def _runtime_environment(model: str, via: str) -> dict[str, str]:
    """The variables this one child gets: a ``gateway:<profile>`` backend's (``via``), or the
    local provider a model name implies. Never written to this process's environment."""
    if via and via != backend.CLAUDE_CODE:
        if not via.startswith(backend.GATEWAY_PREFIX) or not via.removeprefix(
            backend.GATEWAY_PREFIX
        ):
            raise ValidationError(
                f"--backend must be claude-code or gateway:<profile>, got {via!r}"
            )
        return backend.profile_environment(via.removeprefix(backend.GATEWAY_PREFIX), model=model)
    provider_env = backend.inferred_environment(model) if model else {}
    lookup_environment = {**os.environ, **provider_env}
    context_env = backend.context_environment(model, lookup_environment) if model else {}
    return {**provider_env, **context_env, **backend.qwen_environment(model)}


def open_terminal_session(
    prompt: str,
    cwd: Path,
    *,
    model: str = "",
    effort: str = "",
    terminal: str = "auto",
    mode: str = "",
    permission_prompts: str = "",
    name: str = "",
    bare: bool = False,
    instructions_file: Path | None = None,
    mcp_config: Path | None = None,
    settings: Path | None = None,
    setting_sources: str = "",
    via: str = "",
) -> tuple[str | None, str]:
    """Open a NEW **live** Claude session in a real terminal; returns ``(sid, where)``.

    The session id is generated up front and passed as ``--session-id`` so the caller can
    report it immediately, before Claude has written anything. ``terminal="auto"`` targets
    a new VS Code tab through the extension when VS Code is running, else a Konsole
    window — both of which :func:`send_live` can inject into later, unlike a headless
    ``claude -p`` session. An empty ``model`` or ``mode`` is the configured one.
    """
    sid = str(uuid.uuid4())
    found = config.load()
    model = model or found["model"]
    runtime_environment = _runtime_environment(model, via)
    arguments = [
        paths.CLAUDE_BIN,
        "--permission-mode",
        mode or found["permission_mode"],
        "--session-id",
        sid,
    ]
    if permission_prompts:
        arguments += ["--permission-prompts", permission_prompts]
    if bare:
        arguments.append("--bare")
    if setting_sources:
        arguments += ["--setting-sources", setting_sources]
    if settings:
        arguments += ["--settings", str(settings)]
    if instructions_file:
        arguments += ["--append-system-prompt-file", str(instructions_file)]
    if mcp_config:
        arguments += ["--mcp-config", str(mcp_config), "--strict-mcp-config"]
    if runtime_environment:
        arguments = [
            "env",
            *[f"{key}={value}" for key, value in runtime_environment.items()],
            *arguments,
        ]
    command = shlex.join(arguments)
    if name:
        command += f" --name {shlex.quote(name)}"
    if model:
        command += f" --model {shlex.quote(model)}"
    if effort:
        command += f" --effort {shlex.quote(effort)}"
    if prompt:
        command += f" {shlex.quote(prompt)}"

    if terminal == "tmux":
        # A new session is often launched from inside Claude Code. Use the same clean
        # tmux environment as managed workers so CLAUDECODE/session variables from the
        # parent do not turn it into a child session or suppress project customizations.
        # Its tmux name is the one :func:`reopen` gives, with no space: ``tmux attach -t`` it.
        title = name or f"claude-{sid[:8]}"
        ok, where = cleanenv.worker_tmux(
            extra_environment={**cleanenv.forwarded_environment(), **runtime_environment}
        ).launch(title, str(cwd), shlex.split(command))
        where = f"tmux attach -t {shlex.quote(title)}" if ok else where
    else:
        title = name or f"claude {sid[:8]}"
        ok, where = terminals.open_terminal(command, cwd, name=title, terminal=terminal)
    return (sid if ok else None), where


def reopen(sid: str, terminal: str = "") -> tuple[str | None, str]:
    """A saved session in a terminal: ``(session id, where)``, or ``(None, why)``.

    It runs in its own directory and on the model that answered last, a local one included.
    One only noted here (:mod:`claude_sessions.noted`) is opened as a copy: whoever holds that
    conversation goes on adding to it, and what is typed must not end up in the middle. It is a
    chat with no tools, so the copy has none either: a local model would read them every time.
    It opens in tmux unless told otherwise, where it waits to be looked at.
    """
    transcript = transcripts.find_session(sid)
    if transcript is None:
        return None, said(
            "no transcript of `{short}` was found", "claude.open_missing", short=sid[:8]
        )
    if archive.running(sid):
        return None, said("`{short}` is already open", "claude.open_live", short=sid[:8])
    cwd = Path(transcripts.session_cwd(transcript) or Path.home())
    model = noted.held(transcript).model
    local = bool(model) and not model.startswith("claude")
    environment = backend.local_environment(model) if local else {}
    command = [paths.CLAUDE_BIN, "--resume", sid]
    opened, copy = sid, noted.is_noted(transcript)
    if copy:
        opened = str(uuid.uuid4())
        command += ["--fork-session", "--session-id", opened, "--strict-mcp-config"]
        command += ["--tools", "", "--permission-mode", "plan"]
    if local:
        command += ["--model", model]
    title = f"claude-{opened[:8]}"
    if terminal in ("", "tmux"):
        extra = {**cleanenv.forwarded_environment(), **environment}
        ok, where = cleanenv.worker_tmux(extra_environment=extra).launch(title, str(cwd), command)
        where = f"tmux attach -t {title}" if ok else where
    else:
        prefix = ["env", *(f"{k}={v}" for k, v in environment.items())] if environment else []
        line = shlex.join([*prefix, *command])
        ok, where = terminals.open_terminal(line, cwd, name=title, terminal=terminal)
    return (opened if ok else None), where


def create_headless(
    prompt: str,
    cwd: Path,
    model: str = "",
    *,
    name: str = "",
    mode: str = "",
    permission_prompts: str = "",
    bare: bool = False,
    instructions_file: Path | None = None,
    mcp_config: Path | None = None,
    settings: Path | None = None,
    setting_sources: str = "",
    via: str = "",
) -> tuple[str | None, str]:
    """Create a fresh headless session (``claude -p``); returns ``(session_id, answer)``.

    Headless sessions have no terminal, so they never show as live — they can only be
    resumed later by id. Use :func:`open_terminal_session` when the session should be
    visible and injectable.
    """
    model = model or config.get("model")
    runtime_environment = _runtime_environment(model, via)
    command = [paths.CLAUDE_BIN]
    if mode:
        command += ["--permission-mode", mode]
    if permission_prompts:
        command += ["--permission-prompts", permission_prompts]
    if name:
        command += ["--name", name]
    if bare:
        command.append("--bare")
    if setting_sources:
        command += ["--setting-sources", setting_sources]
    if settings:
        command += ["--settings", str(settings)]
    if instructions_file:
        command += ["--append-system-prompt-file", str(instructions_file)]
    if mcp_config:
        command += ["--mcp-config", str(mcp_config), "--strict-mcp-config"]
    command += ["-p", prompt, "--output-format", "json"]
    if model:
        command += ["--model", model]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=paths.RESUME_TIMEOUT,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **runtime_environment},
            check=False,
        )
        data = json.loads(result.stdout or "{}")
    except (json.JSONDecodeError, OSError, subprocess.TimeoutExpired) as exc:
        return None, said("could not create the session: {why}", "claude.not_created", why=exc)
    return data.get("session_id"), (data.get("result") or NO_OUTPUT)


def structured_command(
    prompt: str,
    schema: str,
    *,
    flags: list[str],
    resume: str = "",
    session_id: str = "",
    model: str = "",
) -> list[str]:
    """``claude -p`` for one structured headless turn: a new session (``session_id``, chosen by
    the caller so it is known before the first byte) or ``resume``, the answer an object for
    ``schema`` (JSON text), streamed (``stream-json`` with partial messages)."""
    command = [paths.CLAUDE_BIN, *flags]
    if resume:
        command += ["--resume", resume]
    elif session_id:
        command += ["--session-id", session_id]
    command += [
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--verbose",
        "--json-schema",
        schema,
    ]
    if model:
        command += ["--model", model]
    return command


def stream_headless(
    command: list[str], cwd: Path, *, via: str = "", model: str = "", timeout: float | None = None
) -> Iterator[dict[str, Any]]:
    """The JSON lines of a headless ``claude -p``, as they come. A line that is not JSON is
    skipped; the process is killed when ``timeout`` (default: the resume limit) passes, and
    a final ``{"type": "result", "is_error": true, ...}`` says why it ended without one.

    The child's environment is built as a tmux worker's is: this process's without the
    launching Claude session's variables, then the configured backend's worker variables
    (none when ``via`` names a backend of its own), then ``via``'s. Nothing is written into
    this process's environment."""
    limit = paths.RESUME_TIMEOUT if timeout is None else timeout
    try:
        configured = {} if via else backend.worker_environment()
        if model:
            configured.pop(backend.CLAUDE_DISABLE_ARTIFACT_ENV, None)
        environment = {
            **cleanenv.clean_environ(os.environ),
            **configured,
            **(_runtime_environment(model, via) if via else backend.qwen_environment(model)),
        }
    except BridgeError as exc:  # a backend that will not configure: nothing is started
        reason = f"{exc.message} ({exc.detail})" if exc.detail else exc.message
        yield {"type": "result", "is_error": True, "result": f"claude did not start: {reason}"}
        return
    with tempfile.TemporaryFile(mode="w+") as errors:  # a pipe nobody reads can fill and stall
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                env=environment,
            )
        except OSError as exc:
            yield {"type": "result", "is_error": True, "result": f"claude did not start: {exc}"}
            return
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(limit, expire)
        timer.start()
        finished = False
        try:
            assert process.stdout is not None
            for line in process.stdout:
                try:
                    found = json.loads(line)
                except ValueError:
                    continue
                if isinstance(found, dict):
                    finished = finished or found.get("type") == "result"
                    yield found
            process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
        if finished:
            return
        errors.seek(0)
        error = errors.read().strip()
        if expired.is_set():
            why: str = said("claude timed out ({limit}s)", "claude.timed_out", limit=limit)
        else:
            ended = f"claude ended ({process.returncode}) without an answer"
            why = classify_issue(error) or error or ended
        yield {"type": "result", "is_error": True, "result": str(why)}
