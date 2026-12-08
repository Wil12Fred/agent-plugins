"""Giving an instruction to a Claude session, and starting new ones.

* ``claude --resume`` is **cwd-scoped**: it must run from the session's own project
  directory, which is read back from the transcript's ``cwd`` field.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
import uuid
from pathlib import Path

import terminals
from opscore.said import Said, said

from claude_sessions import backend, cleanenv, config, live, paths, transcripts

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
) -> tuple[int, str]:
    """Run ``claude --resume <sid> -p <instruction>`` from the session's own project.

    ``--fork-session`` branches a new session id, which is the only way to drive a target
    that is still open in a terminal without injecting into it.
    """
    limit = paths.RESUME_TIMEOUT if timeout is None else timeout
    transcript = transcripts.find_session(full_sid)
    prompt = instruction + suffix
    command = [
        paths.CLAUDE_BIN,
        "--resume",
        full_sid,
        *(["--fork-session"] if fork else []),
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
            check=False,
        )
    except FileNotFoundError:
        return 3, Said("the claude CLI is not on PATH", "claude.not_installed")
    except subprocess.TimeoutExpired:
        return 3, said("claude timed out ({limit}s)", "claude.timed_out", limit=limit)
    out = (result.stdout or "").strip() or (result.stderr or "").strip() or NO_OUTPUT
    issue = classify_issue(out)
    return (0 if issue else result.returncode), (issue or out)


def dispatch(
    sid: str,
    instruction: str,
    *,
    wait_timeout: float | None = None,
    fork: bool = False,
    suffix: str = "",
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
    if pid:
        previous = transcripts.last_response(full_sid)
        ok, info = live.send_live(pid, instruction)
        if not ok:
            return 3, said(
                "could not type into the live session: {info}", "claude.not_typed", info=info
            )
        answer = wait_for_new_response(full_sid, previous, timeout=wait_timeout)
        return 0, classify_issue(answer) or answer
    return resume(full_sid, instruction, fork=fork, suffix=suffix)


def open_terminal_session(
    prompt: str,
    cwd: Path,
    *,
    model: str = "",
    terminal: str = "auto",
    mode: str = "",
    permission_prompts: str = "",
    name: str = "",
    bare: bool = False,
    instructions_file: Path | None = None,
    mcp_config: Path | None = None,
    settings: Path | None = None,
    setting_sources: str = "",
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
    provider_env = backend.inferred_environment(model) if model else {}
    lookup_environment = {**os.environ, **provider_env}
    context_env = backend.context_environment(model, lookup_environment) if model else {}
    runtime_environment = {**provider_env, **context_env}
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
    if prompt:
        command += f" {shlex.quote(prompt)}"

    title = name or f"claude {sid[:8]}"
    if terminal == "tmux":
        # A new session is often launched from inside Claude Code. Use the same clean
        # tmux environment as managed workers so CLAUDECODE/session variables from the
        # parent do not turn it into a child session or suppress project customizations.
        ok, where = cleanenv.worker_tmux(
            extra_environment={**cleanenv.forwarded_environment(), **runtime_environment}
        ).launch(title, str(cwd), shlex.split(command))
    else:
        ok, where = terminals.open_terminal(command, cwd, name=title, terminal=terminal)
    return (sid if ok else None), where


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
) -> tuple[str | None, str]:
    """Create a fresh headless session (``claude -p``); returns ``(session_id, answer)``.

    Headless sessions have no terminal, so they never show as live — they can only be
    resumed later by id. Use :func:`open_terminal_session` when the session should be
    visible and injectable.
    """
    model = model or config.get("model")
    provider_env = backend.inferred_environment(model) if model else {}
    lookup_environment = {**os.environ, **provider_env}
    context_env = backend.context_environment(model, lookup_environment) if model else {}
    runtime_environment = {**provider_env, **context_env}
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
