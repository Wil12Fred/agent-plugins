"""A structured headless turn: ``codex exec --json --output-schema`` read as it streams.

What the CLI does, measured with codex-cli 0.174.0 (2026-12-08; ``tests/fixtures/`` holds
that run, ids and paths scrubbed):

* ``codex exec`` reads stdin when it is not a terminal, even with a prompt given ("Reading
  additional input from stdin..."), and waits for it to close: stdin is always ``/dev/null``;
* with ``--json`` stdout is JSONL: ``thread.started {thread_id}`` first (the session id, known
  before the answer), ``turn.started``, one ``item.completed`` whose item is an
  ``agent_message`` with the whole answer as JSON text, then ``turn.completed {usage}``. There
  are no partial deltas of the message: the object arrives in one piece;
* a failure is ``error {message}`` and ``turn.failed {error: {message}}``, the message often
  the upstream's JSON body (with its ``status``); exit code 1;
* ``codex exec resume <id>`` takes ``--json``, ``--output-schema``, ``-o``, ``-m``, ``-c``,
  ``--ignore-user-config``, ``--ignore-rules``, ``--skip-git-repo-check``, but not
  ``--sandbox`` or ``-C``: the sandbox is set with ``-c sandbox_mode=...`` (the thread's
  stored one is read-only anyway) and the folder is the process's own;
* an id it does not know is ``thread/resume failed: no rollout found`` on stderr, exit 1, no
  JSONL; it never starts another conversation in its place;
* ``-c developer_instructions=...`` reaches the model; given again on resume it is not added a
  second time to the transcript;
* ``--output-schema`` is sent in strict mode: every object needs ``additionalProperties:
  false`` and every property in ``required``, or the turn fails with ``invalid_json_schema``.
  :func:`strict_problems` says so before a process is spent on it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from opscore.env import env_file_names
from opscore.errors import ConfigError
from opscore.jsonschema import partial

from codex_sessions.workerspec import HEADLESS_SANDBOX, CodexWorker, mcp_servers

Emit = Callable[[str, Mapping[str, Any]], None]
PRIVATE_VARS = ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED")
"""What Codex exports to the commands it runs: a turn started from one must not inherit them."""


NO_TOOLS_FEATURES = (
    "shell_tool",
    "unified_exec",
    "code_mode_host",
    "view_image",
    "image_generation",
    "browser_use",
    "browser_use_external",
    "computer_use",
    "in_app_browser",
    "in_app_local_automation",
    "plugins",
    "apps",
    "multi_agent",
    "goals",
    "sleep_tool",
    "tool_suggest",
    "hooks",
    "worktrees",
)
"""The features that give a turn a built-in tool, each turned off by ``tools = []``. Measured
with codex-cli 0.177.4 (2026-12-25, ``codex features list`` and a turn asked to name its tools
and read ``/etc/hostname``): with the shell and unified exec off, code mode's ``exec`` still ran
commands and ``view_image`` still opened files; with all of these off, the file stayed unread.
What remains is in-thread only: ``apply_patch`` (the read-only sandbox refuses it), the MCP
resource readers (of the worker's ``mcp_config`` servers only) and the thread's own
collaboration tools, whose ``list_agents`` lists the thread alone, never another session. With
an ``mcp_config`` server the code-mode host stays on, because Codex calls MCP tools through it
(measured 2026-12-26: off, the call fails "code-mode host is disabled"); its ``exec`` then had
no import, ``fs``, ``fetch``, ``Deno`` or command, and /etc/hostname stayed unread."""
NO_TOOLS = [
    *(arg for name in NO_TOOLS_FEATURES for arg in ("-c", f"features.{name}=false")),
    "-c",
    'web_search="disabled"',
]


def _toml(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


KEY_PLACEHOLDER = "{key}"
"""In a headless worker's ``mcp_config``, the key of the session the turn is for (a learner's
tutor: ``study-tutor mcp --learner {key}``), the same placeholder every engine replaces."""
KEY_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


def mcp_overrides(spec: CodexWorker, key: str) -> list[str]:
    """``-c mcp_servers.<name>.…`` for each server of ``spec.mcp_config``, ``{key}`` the turn's
    key; after ``mcp_servers={}``, so these and no others. A file that names the placeholder
    with no usable key refuses, rather than starting a server for the key ``{key}``."""
    if spec.mcp_config is None:
        return []
    text = spec.mcp_config.read_text(encoding="utf-8")
    if KEY_PLACEHOLDER in text:
        if not KEY_SHAPE.match(key):
            raise ConfigError(
                f"{spec.mcp_config}: names {KEY_PLACEHOLDER} but the turn has no key",
                detail="only a keyed session's turn can start a server for its key",
            )
        text = text.replace(KEY_PLACEHOLDER, json.dumps(key)[1:-1])
    flags: list[str] = []
    for name, server in mcp_servers(spec.mcp_config, spec.session, text).items():
        flags += ["-c", f"mcp_servers.{name}.command={_toml(server['command'])}"]
        flags += ["-c", f"mcp_servers.{name}.args={json.dumps(server['args'], ensure_ascii=False)}"]
        if server["env"]:
            # One inline table: a dotted `env."NAME"=...` reaches Codex 0.180.0 as no variable
            # at all, and the server, missing its folders, closes before the handshake
            # (measured 2026-12-31, exec and app-server alike: the turn ran with no tool).
            table = ", ".join(f"{_toml(k)} = {_toml(v)}" for k, v in server["env"].items())
            flags += ["-c", f"mcp_servers.{name}.env={{{table}}}"]
        # Nobody is there to approve a call, and approvals are never asked: without this every
        # tool of the worker's own server is refused ("requires approval, but approval policy
        # is never", measured 2026-12-31). Only these servers are given; no other tool is.
        flags += ["-c", f'mcp_servers.{name}.default_tools_approval_mode="approve"']
    return flags


def overrides(spec: CodexWorker, key: str = "") -> list[str]:
    """The ``-c`` overrides every headless turn runs under, by ``exec`` or the app-server:
    read-only, approvals never, ``mcp_servers={}`` and then the worker's own servers only,
    every built-in tool off when ``tools = []``, the worker's instructions."""
    flags = [
        "-c",
        f"sandbox_mode={_toml(HEADLESS_SANDBOX)}",
        "-c",
        'approval_policy="never"',
        "-c",
        "mcp_servers={}",
    ]
    servers = mcp_overrides(spec, key)
    flags += servers
    if spec.tools == ():
        # Codex 0.177.4 calls an MCP tool through the code-mode host: with it off the call fails
        # ("code-mode host is disabled"). With every other feature off, its `exec` reaches only
        # the turn's own tools: no import, no fs, no fetch, no command (measured 2026-12-26).
        keep = {"code_mode_host"} if servers else set()
        flags += [
            arg
            for name in NO_TOOLS_FEATURES
            if name not in keep
            for arg in ("-c", f"features.{name}=false")
        ]
        flags += ["-c", 'web_search="disabled"']
    if spec.instructions_file is not None:
        text = spec.instructions_file.read_text(encoding="utf-8")
        flags += ["-c", f"developer_instructions={_toml(text)}"]
    return flags


def command(
    binary: str,
    spec: CodexWorker,
    prompt: str,
    schema_file: Path,
    *,
    resume: str = "",
    key: str = "",
) -> list[str]:
    """One headless turn: ``codex exec`` (a new session) or ``codex exec resume <id>``.

    No user configuration (so no MCP server and no model or approval of the user's), no
    execpolicy rules, :func:`overrides`; the prompt after ``--`` (one that starts with a dash
    is text, not an option)."""
    flags = [
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--ignore-rules",
        "--output-schema",
        str(schema_file),
        *overrides(spec, key),
    ]
    if spec.model:
        flags += ["--model", spec.model]
    if resume:
        return [binary, "exec", "resume", *flags, "--", resume, prompt]
    return [binary, "exec", "--sandbox", HEADLESS_SANDBOX, *flags, "--", prompt]


def app_server_command(binary: str, spec: CodexWorker, key: str = "") -> list[str]:
    """The kept process of a ``transport = "app-server"`` worker, for one key."""
    # It has no --ignore-user-config: the user's memories are kept out here.
    return [binary, "app-server", *overrides(spec, key), "-c", "features.memories=false"]


def private_test() -> Callable[[str], bool]:
    """Whether a variable must not reach a session started from here: :data:`PRIVATE_VARS`, and
    every name of the project's `.env` but Codex's own (``CODEX_…``, ``OPENAI_…``)."""
    from_file = {n for n in env_file_names() if not n.startswith(("CODEX_", "OPENAI_"))}
    return lambda name: name in PRIVATE_VARS or name in from_file


def environment() -> dict[str, str]:
    """This process's, without what belongs to the launching session or the project's `.env`."""
    private = private_test()
    return {k: v for k, v in os.environ.items() if not private(k)}


def stream(
    argv: list[str],
    cwd: Path,
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
) -> Iterator[dict[str, Any]]:
    """The JSON lines of one ``codex exec``, as they come. A line that is not JSON is skipped;
    the process is killed past ``timeout``. When it ends without ``turn.completed`` or
    ``turn.failed``, a last ``{"type": "exited", "code", "stderr", "timed_out"}`` says how."""
    with tempfile.TemporaryFile(mode="w+") as errors:  # a pipe nobody reads can fill and stall
        try:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                env=dict(environment() if env is None else env),
            )
        except OSError as exc:
            yield {"type": "exited", "code": None, "stderr": f"codex did not start: {exc}"}
            return
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(timeout, expire)
        timer.start()
        ended = False
        try:
            assert process.stdout is not None
            for line in process.stdout:
                try:
                    found = json.loads(line)
                except ValueError:
                    continue
                if isinstance(found, dict):
                    ended = ended or found.get("type") in ("turn.completed", "turn.failed")
                    yield found
            process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
        if ended:
            return
        errors.seek(0)
        yield {
            "type": "exited",
            "code": process.returncode,
            "stderr": _last_lines(errors.read()),
            "timed_out": expired.is_set(),
        }


def _last_lines(text: str, count: int = 5) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip() and "Reading additional input" not in ln]
    return "\n".join(lines[-count:])


class Turn:
    """What one turn's lines said: its thread, its answer's text, how it failed."""

    def __init__(self) -> None:
        self.thread = ""
        self.text = ""
        self.usage: Mapping[str, Any] = {}
        self.completed = False
        self.failure = ""
        self.exited: Mapping[str, Any] = {}


def relay(
    lines: Iterable[Mapping[str, Any]],
    emit: Emit,
    *,
    resumed: bool,
    measure: Callable[[str], Mapping[str, Any]] | None = None,
) -> Turn:
    """Read one turn's lines: ``start`` once the thread is known, then one ``status``
    ``prompt`` (contract v1.1: "thinking" - the CLI says nothing of its stages), ``json.delta``
    with the object as it grows (``agent_message.delta`` lines, from the app-server) or when the
    answer arrives (in one piece: ``exec`` streams no partial message), ``usage`` at the end -
    once the lines are over (the process has ended, so its transcript is written), with
    what ``measure(thread)`` adds (:func:`rollout_context`)."""
    turn = Turn()
    began = time.monotonic()
    streamed, streaming = "", None
    shown: Any = None
    for line in lines:
        kind = line.get("type")
        if kind == "thread.started" and not turn.thread:
            turn.thread = str(line.get("thread_id") or "")
            if turn.thread:
                emit("start", {"session_id": turn.thread, "resumed": resumed})
                elapsed = round((time.monotonic() - began) * 1000)
                emit("status", {"stage": "prompt", "elapsed_ms": elapsed})
        elif kind == "agent_message.delta":
            if line.get("item") != streaming:  # another message: "I'll look that up", then JSON
                streaming, streamed = line.get("item"), ""
            streamed += str(line.get("delta") or "")
            found = partial(streamed)
            if isinstance(found, dict) and found != shown:
                shown = found
                emit("json.delta", {"partial": found})
        elif kind == "item.completed":
            item = line.get("item") or {}
            if isinstance(item, Mapping) and item.get("type") == "agent_message":
                turn.text = str(item.get("text") or "")
                found = parsed(turn.text)
                if isinstance(found, dict) and found != shown:
                    shown = found
                    emit("json.delta", {"partial": found})
        elif kind == "turn.completed":
            turn.completed = True
            usage = line.get("usage") or {}
            turn.usage = usage if isinstance(usage, Mapping) else {}
        elif kind == "turn.failed":
            error = line.get("error") or {}
            turn.failure = str(error.get("message") if isinstance(error, Mapping) else error)
        elif kind == "error" and not turn.failure:
            turn.failure = str(line.get("message") or "")
        elif kind == "exited":
            turn.exited = line
    if turn.completed:
        said = {
            "input_tokens": int(turn.usage.get("input_tokens") or 0),
            "output_tokens": int(turn.usage.get("output_tokens") or 0),
            "cached_input_tokens": int(turn.usage.get("cached_input_tokens") or 0),
        }
        if measure is not None and turn.thread:
            said.update(measure(turn.thread))
        emit("usage", said)
    return turn


THREAD = re.compile(r"^[0-9A-Za-z-]{8,64}$")


def rollout_context(home: Path, thread: str) -> dict[str, int]:
    """How full the thread's context is after its last turn, as Codex itself counted it.

    ``turn.completed``'s ``usage`` is the thread's running total (a resumed turn's
    ``input_tokens`` adds every earlier turn's: the recorded run says 16743, then 33513 for a
    second turn of 16770), so it is not the context. Codex's transcript
    (``<home>/sessions/YYYY/MM/DD/rollout-<time>-<thread>.jsonl``, one per thread, a resumed
    turn appended) has a ``token_count`` event after each model call whose ``info`` holds
    ``last_token_usage`` (that call: its input, cached input included, is the whole
    conversation it was sent) and ``model_context_window`` (the window Codex runs the model
    with: the catalog's ``context_window`` times its ``effective_context_window_percent``).

    ``{"context_tokens": input + output of the last call, "context_window"}``, each only when
    found; ``{}`` when the transcript cannot be read."""
    if not THREAD.match(thread):
        return {}
    found: Mapping[str, Any] | None = None
    try:
        paths = sorted(Path(home).glob(f"sessions/*/*/*/rollout-*-{thread}.jsonl"))
        for path in paths:
            with path.open(encoding="utf-8") as lines:
                for raw in lines:
                    if '"token_count"' not in raw:
                        continue
                    try:
                        payload = json.loads(raw).get("payload") or {}
                    except (ValueError, AttributeError):
                        continue
                    # A line of another shape is skipped, never fatal: the turn has answered.
                    if not isinstance(payload, Mapping):
                        continue
                    info = payload.get("info")
                    if payload.get("type") == "token_count" and isinstance(info, Mapping):
                        found = info
    except OSError:
        return {}
    if found is None:
        return {}
    out: dict[str, int] = {}
    last = found.get("last_token_usage")
    if isinstance(last, Mapping):
        given, taken = last.get("input_tokens"), last.get("output_tokens")
        if isinstance(given, int) and isinstance(taken, int) and _count(given) and _count(taken):
            out["context_tokens"] = given + taken
    window = found.get("model_context_window")
    if isinstance(window, int) and _count(window) and window:
        out["context_window"] = window
    return out


def _count(value: Any) -> bool:
    """Whether ``value`` is a token count: a whole number, not negative."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def parsed(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


# --- failures ---------------------------------------------------------------
PLAN_LIMIT = re.compile(r"usage.?limit|usage_not_included|hit your usage", re.IGNORECASE)
"""The signed-in plan's limit is spent: nothing to retry until it resets."""
RATE_LIMIT = re.compile(r"\b429\b|too many requests|rate.?limit", re.IGNORECASE)
SIGNED_OUT = re.compile(r"not logged in|\b401\b|unauthori[sz]ed|login", re.IGNORECASE)
UNREACHABLE = re.compile(
    r"stream disconnected|error sending request|connection (refused|reset)|timed? ?out|dns",
    re.IGNORECASE,
)
BAD_SCHEMA = re.compile(r"invalid_json_schema|invalid schema", re.IGNORECASE)


def classify(message: str) -> tuple[str, bool]:
    """``(code, retryable)`` of the shared error table for a failed turn's message."""
    if PLAN_LIMIT.search(message):
        return "budget", False
    if RATE_LIMIT.search(message):
        return "upstream", True
    if BAD_SCHEMA.search(message):
        return "invalid_schema", False
    if SIGNED_OUT.search(message):
        return "unconfigured", False
    if UNREACHABLE.search(message):
        return "unreachable", True
    return "upstream", False


def readable(message: str) -> str:
    """The upstream's own message when ``message`` is its JSON body; ``message`` otherwise."""
    found = parsed(message)
    if isinstance(found, Mapping):
        inner = found.get("error")
        if isinstance(inner, Mapping) and inner.get("message"):
            status = found.get("status")
            return f"{inner['message']}" + (f" (HTTP {status})" if status else "")
    return message


def strict_problems(schema: Any, at: str = "") -> list[str]:
    """Why Codex would refuse ``schema`` (strict mode): an object without
    ``additionalProperties: false``, or with a property not in ``required``."""
    found: list[str] = []
    if isinstance(schema, Mapping):
        kind = schema.get("type")
        if kind == "object" or (isinstance(kind, list) and "object" in kind):
            here = at or "/"
            if schema.get("additionalProperties") is not False:
                found.append(f"{here}: additionalProperties must be false")
            props = schema.get("properties") or {}
            missing = sorted(set(props) - set(schema.get("required") or []))
            if missing:
                found.append(f"{here}: every property must be required ({', '.join(missing)})")
        for key, value in schema.items():
            if key in ("properties", "definitions", "$defs") and isinstance(value, Mapping):
                for name, sub in value.items():
                    found += strict_problems(sub, f"{at}/{name}")
            elif key in ("items", "additionalProperties", "not"):
                found += strict_problems(value, f"{at}/{key}")
            elif key in ("anyOf", "oneOf", "allOf") and isinstance(value, list):
                for index, sub in enumerate(value):
                    found += strict_problems(sub, f"{at}/{key}/{index}")
    return found
