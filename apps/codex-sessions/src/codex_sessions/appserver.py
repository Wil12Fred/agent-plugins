"""A keyed headless turn through a kept ``codex app-server`` (``transport = "app-server"``).

``codex exec`` starts a process, its MCP servers and the thread on every message, and gives the
answer only once it is whole. ``codex app-server`` (JSON-RPC 2.0 over stdio, one JSON object a
line) stays up between messages: the thread stays loaded, its MCP servers stay started, and the
answer streams (``item/agentMessage/delta``). Measured with codex-cli 0.180.0 (2026-12-31, the
tutor's instructions, schema and MCP server, the account's default model at low effort): after
the first turn the first text came in 0.9-1.5 s and the whole answer in 2.0-2.6 s, against
4-6 s and 5-7 s with ``exec resume``.

What this module relies on, measured with that version:

* ``initialize {clientInfo, capabilities}`` answered, then the ``initialized`` notification;
* ``thread/start {cwd, model, sandbox, approvalPolicy, developerInstructions}`` answers
  ``{thread: {id}}``; ``thread/resume {threadId, ...}`` loads a thread this process has not
  (one ``codex exec`` wrote is the same rollout, so a learner's conversation carries over);
* ``turn/start {threadId, input: [{type: "text", text, text_elements: []}], outputSchema}``,
  then ``item/agentMessage/delta {delta}`` pieces, ``item/completed {item: {type:
  "agentMessage", text}}``, ``thread/tokenUsage/updated {tokenUsage: {total, last,
  modelContextWindow}}``, ``error {error: {message}, willRetry}`` and ``turn/completed {turn:
  {status, error}}`` (status ``completed``, ``failed`` or ``interrupted``);
* a request from the server (an approval, an elicitation) is refused with a JSON-RPC error:
  nobody is there to answer;
* the app-server has no ``--ignore-user-config``. The process is started with the same ``-c``
  overrides as a headless ``exec`` (:func:`codex_sessions.structured.overrides`): read-only,
  approvals never, ``mcp_servers={}`` and then the worker's own servers only, every built-in tool
  off, the worker's instructions. The user's memories feature is off, and their plugins are
  disabled in their own configuration.

One process per worker and key: a learner's MCP server answers for that learner alone, as with
``exec``. A process with no turn for :data:`IDLE` seconds is closed; one whose launch changed
(the instructions file, the MCP file) is replaced on its next turn.

The turn is given back as the lines ``codex exec --json`` prints (``thread.started``,
``item.completed``, ``turn.completed {usage}``, ``turn.failed``, ``error``, ``exited``) plus
``agent_message.delta {item, delta}``, so :func:`codex_sessions.structured.relay` reads both.
"""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from queue import Empty, Queue
from typing import IO, Any

from codex_sessions.structured import environment

_log = logging.getLogger(__name__)

IDLE = 600.0
"""A process with no turn for this long is closed (a learner who left)."""
START_TIMEOUT = 60.0
"""For ``initialize``, ``thread/start`` and ``thread/resume`` to answer."""
CLIENT = {"name": "codex-sessions", "title": "codex-sessions", "version": "0.1.0"}
REFUSED = -32601
"""The JSON-RPC error a request of the server is answered with."""
ENDED = object()
"""Put in a connection's inbox once its process stops writing."""


class Failed(Exception):
    """The process did not start or answer: its last words."""


class Connection:
    """One ``codex app-server`` process: requests by id, notifications in order."""

    def __init__(self, argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> None:
        self.argv = list(argv)
        # closed by close(): it outlives this call
        self.errors: IO[str] = tempfile.TemporaryFile(mode="w+")  # noqa: SIM115
        try:
            self.process = subprocess.Popen(
                self.argv,
                cwd=cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.errors,
                text=True,
                bufsize=1,
                env=dict(env),
            )
        except OSError as exc:
            self.errors.close()
            raise Failed(f"codex app-server did not start: {exc}") from exc
        self.inbox: Queue[Any] = Queue()
        self.replies: dict[int, Queue[Mapping[str, Any]]] = {}
        self.lock = threading.Lock()
        """Held for a whole turn: one at a time per process."""
        self.write_lock = threading.Lock()
        self.next_id = 0
        self.loaded: set[str] = set()
        self.mcp_settled: set[str] = set()
        self.efforts: dict[str, str] = {}
        """The effort last told to each thread: it keeps it for its later turns."""
        """MCP servers this process has started (ready or failed): they serve every thread of
        it, and a later thread is told nothing of them (measured 2026-12-31)."""
        self.used = time.monotonic()
        threading.Thread(target=self._read, daemon=True, name="codex-app-server").start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            ident = message.get("id")
            if "method" in message and ident is not None:
                self._write({"id": ident, "error": {"code": REFUSED, "message": "refused"}})
            elif isinstance(ident, int) and ident in self.replies:
                self.replies[ident].put(message)
            elif "method" in message:
                self.inbox.put(message)
        self.inbox.put(ENDED)
        for waiting in list(self.replies.values()):
            waiting.put({"error": {"message": "codex app-server ended"}})

    def _write(self, message: Mapping[str, Any]) -> None:
        with self.write_lock:
            assert self.process.stdin is not None
            try:
                self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass  # the reader sees the end and says so

    def notify(self, method: str, params: Any) -> None:
        self._write({"method": method, "params": params})

    def send(self, method: str, params: Any) -> Queue[Mapping[str, Any]]:
        """Send a request; the queue its answer arrives in."""
        with self.write_lock:
            self.next_id += 1
            ident = self.next_id
        waiting: Queue[Mapping[str, Any]] = Queue()
        self.replies[ident] = waiting
        self._write({"id": ident, "method": method, "params": params})
        return waiting

    def call(self, method: str, params: Any, timeout: float = START_TIMEOUT) -> Mapping[str, Any]:
        """A request's ``result``; raises :class:`Failed` with its error, or past ``timeout``."""
        waiting = self.send(method, params)
        try:
            answer = waiting.get(timeout=timeout)
        except Empty:
            raise Failed(f"codex app-server did not answer {method} in {timeout:g}s") from None
        if "error" in answer:
            error = answer["error"]
            said = error.get("message") if isinstance(error, Mapping) else error
            raise Failed(f"{method} failed: {said}" + self.last_words())
        result = answer.get("result")
        return result if isinstance(result, Mapping) else {}

    def alive(self) -> bool:
        return self.process.poll() is None

    def last_words(self) -> str:
        """The end of what the process wrote to stderr, after a newline; ``""`` if nothing."""
        try:
            self.errors.flush()
            self.errors.seek(0)
            lines = [ln for ln in self.errors.read().splitlines() if ln.strip()]
        except (OSError, ValueError):
            return ""
        return ("\n" + "\n".join(lines[-5:])) if lines else ""

    def close(self) -> None:
        if self.alive():
            with contextlib.suppress(OSError, ValueError):
                assert self.process.stdin is not None
                self.process.stdin.close()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        with contextlib.suppress(OSError, ValueError):
            self.errors.close()


def started(argv: Sequence[str], cwd: Path) -> Connection:
    """A process, initialised."""
    connection = Connection(argv, cwd, environment())
    try:
        connection.call("initialize", {"clientInfo": CLIENT, "capabilities": None})
    except Failed:
        connection.close()
        raise
    connection.notify("initialized", {})
    return connection


class Pool:
    """The running processes, one per worker and key."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running: dict[tuple[str, str], Connection] = {}

    def take(self, session: str, key: str, argv: Sequence[str], cwd: Path) -> Connection:
        """The process for ``(session, key)``, started (or replaced, when its launch changed)."""
        self.sweep()
        with self.lock:
            found = self.running.get((session, key))
            if found is not None and found.alive() and found.argv == list(argv):
                found.used = time.monotonic()
                return found
            if found is not None:
                del self.running[(session, key)]
        if found is not None:
            with found.lock:  # a turn still running on the old one ends first
                found.close()
        fresh = started(argv, cwd)
        with self.lock:
            self.running[(session, key)] = fresh
        return fresh

    def drop(self, session: str, key: str, connection: Connection) -> None:
        """Forget a process that failed (closing it), so the next turn starts another."""
        with self.lock:
            if self.running.get((session, key)) is connection:
                del self.running[(session, key)]
        connection.close()

    def sweep(self, now: float | None = None) -> None:
        """Close every process idle past :data:`IDLE`, or dead."""
        now = time.monotonic() if now is None else now
        with self.lock:
            gone = [
                (k, c)
                for k, c in self.running.items()
                if not c.alive() or (not c.lock.locked() and now - c.used > IDLE)
            ]
            for k, _ in gone:
                del self.running[k]
        for _, connection in gone:
            connection.close()

    def close_all(self) -> None:
        with self.lock:
            every = list(self.running.values())
            self.running.clear()
        for connection in every:
            connection.close()


POOL = Pool()


def _sweeper() -> None:
    while True:
        time.sleep(60)
        POOL.sweep()


threading.Thread(target=_sweeper, daemon=True, name="codex-app-server-sweeper").start()


def _usage(token_usage: Mapping[str, Any]) -> dict[str, int]:
    """``turn.completed``'s ``usage`` as ``exec`` gives it: the thread's running totals."""
    total = token_usage.get("total") or {}
    if not isinstance(total, Mapping):
        return {}
    return {
        "input_tokens": int(total.get("inputTokens") or 0),
        "output_tokens": int(total.get("outputTokens") or 0),
        "cached_input_tokens": int(total.get("cachedInputTokens") or 0),
    }


MCP_SETTLED = ("ready", "failed")
MCP_WAIT = 60.0
"""The longest a turn waits for its MCP servers (a cold tutor server took 14 s): past it the turn
fails and says why, rather than thinking until its own timeout."""


def mcp_ready(
    connection: Connection,
    sid: str,
    servers: Sequence[str],
    deadline: float,
    stop: threading.Event | None = None,
) -> None:
    """Wait until each of ``servers`` has started for the thread ``sid`` just loaded. The
    app-server does not wait: a turn sent before its MCP servers are ready runs without
    their tools, and says nothing of it (measured 2026-12-31, a cold tutor server: 1-14 s).
    The servers are the process's: once started for its first thread, a later thread is told
    nothing, so only those this process has not started yet are waited for.
    A server that failed is said in the log and the turn goes on without it, as ``exec``'s
    would; raises :class:`Failed` past ``deadline`` or when the process ends. Returns at once
    once ``stop`` is set: the turn is given up, and is not started."""
    waiting = set(servers) - connection.mcp_settled
    while waiting:
        if stop is not None and stop.is_set():
            return
        left = deadline - time.monotonic()
        if left <= 0:
            raise Failed(f"MCP server(s) {', '.join(sorted(waiting))} not ready in time")
        try:
            message = connection.inbox.get(timeout=min(left, 0.2))
        except Empty:
            continue
        if message is ENDED:
            raise Failed("codex app-server ended" + connection.last_words())
        params = message.get("params") or {}
        if not isinstance(params, Mapping) or params.get("threadId") not in (sid, None):
            continue
        if name := _settled(connection, message):
            waiting.discard(name)


def _settled(connection: Connection, message: Any) -> str:
    """An MCP server's startup settled (ready or failed): kept as the process's, its name; else
    ``""``."""
    if (
        not isinstance(message, Mapping)
        or message.get("method") != "mcpServer/startupStatus/updated"
    ):
        return ""
    params = message.get("params") or {}
    if not isinstance(params, Mapping) or params.get("status") not in MCP_SETTLED:
        return ""
    name = str(params.get("name") or "")
    connection.mcp_settled.add(name)
    if params.get("status") == "failed":
        _log.warning("MCP server %s failed: %s", params.get("name"), params.get("error"))
    return name


def turn_lines(
    connection: Connection,
    thread: Mapping[str, Any],
    *,
    resume: str,
    prompt: str,
    schema: Any,
    timeout: float,
    servers: Sequence[str] = (),
    stop: threading.Event | None = None,
    effort: str = "",
    default_effort: Callable[[], str] = lambda: "",
) -> Iterator[dict[str, Any]]:
    """One turn on ``connection``, as ``exec --json`` lines (see the module's docstring).

    ``thread``: what ``thread/start`` and ``thread/resume`` are given (cwd, model, sandbox,
    approvals, instructions); ``resume``: the thread to continue, ``""`` for a new one;
    ``servers``: the MCP servers a thread loaded here starts, waited for before the turn.
    ``stop``, once set, gives the turn up: before ``turn/start`` it is never started; after, it is
    interrupted (``turn/interrupt``); either way the last line is ``turn.cancelled``."""
    began = time.monotonic()
    with connection.lock:
        connection.used = time.monotonic()
        # Notifications of an earlier turn that ended early (a timeout, or given up) are not this
        # turn's; but an MCP server settling is the process's, and kept (one given up in the wait).
        while True:
            try:
                early = connection.inbox.get_nowait()
            except Empty:
                break
            _settled(connection, early)
        try:
            loading = resume not in connection.loaded if resume else True
            if resume and loading:
                connection.call(
                    "thread/resume", {"threadId": resume, **thread, "excludeTurns": True}
                )
                sid = resume
            elif resume:
                sid = resume
            else:
                answer = connection.call("thread/start", dict(thread))
                sid = str((answer.get("thread") or {}).get("id") or "")
                if not sid:
                    raise Failed("thread/start gave no thread id")
            if loading:
                mcp_ready(connection, sid, servers, min(began + timeout, began + MCP_WAIT), stop)
        except Failed as exc:
            message = str(exc)
            if "no rollout found" in message or "not found" in message:
                message = f"no rollout found: {message}"
            yield {"type": "exited", "code": None, "stderr": message, "timed_out": False}
            return
        if stop is not None and stop.is_set():
            # Given up, maybe in the MCP wait: not counted as loaded, so the next turn on it
            # waits for what has not settled yet.
            yield {"type": "thread.started", "thread_id": sid}
            yield {"type": "turn.cancelled"}
            return
        connection.loaded.add(sid)
        yield {"type": "thread.started", "thread_id": sid}
        # A thread keeps the effort it was told: "" after another is the model's own again, told.
        told = effort or (default_effort() if connection.efforts.get(sid) else "")
        connection.efforts[sid] = effort
        waiting = connection.send(
            "turn/start",
            {
                "threadId": sid,
                "input": [{"type": "text", "text": prompt, "text_elements": []}],
                "outputSchema": schema,
                # For this turn and the thread's later ones; "": the thread's own.
                **({"effort": told} if told else {}),
            },
        )
        usage: Mapping[str, Any] = {}
        turn_id = ""
        interrupted = False
        while True:
            if stop is not None and stop.is_set() and turn_id and not interrupted:
                # Its end comes as `turn/completed`, status "interrupted".
                connection.send("turn/interrupt", {"threadId": sid, "turnId": turn_id})
                interrupted = True
            left = timeout - (time.monotonic() - began)
            if left <= 0:
                if turn_id:
                    connection.send("turn/interrupt", {"threadId": sid, "turnId": turn_id})
                yield {"type": "exited", "code": None, "stderr": "", "timed_out": True}
                return
            reply: Mapping[str, Any] | None
            try:
                reply = waiting.get_nowait()
            except Empty:
                reply = None
            if reply is not None:
                waiting = Queue()  # answered once
                if "error" in reply:
                    error = reply["error"]
                    said = error.get("message") if isinstance(error, Mapping) else error
                    yield {"type": "turn.failed", "error": {"message": str(said)}}
                    return
                turn_id = str(((reply.get("result") or {}).get("turn") or {}).get("id") or "")
            try:
                message = connection.inbox.get(timeout=min(left, 0.2))
            except Empty:
                continue
            if message is ENDED:
                yield {
                    "type": "exited",
                    "code": connection.process.poll(),
                    "stderr": "codex app-server ended" + connection.last_words(),
                    "timed_out": False,
                }
                return
            method = message.get("method")
            params = message.get("params") or {}
            if not isinstance(params, Mapping) or params.get("threadId", sid) != sid:
                continue
            if method == "item/agentMessage/delta":
                yield {
                    "type": "agent_message.delta",
                    "item": str(params.get("itemId") or ""),
                    "delta": str(params.get("delta") or ""),
                }
            elif method == "item/completed":
                item = params.get("item") or {}
                if isinstance(item, Mapping) and item.get("type") == "agentMessage":
                    yield {
                        "type": "item.completed",
                        "item": {"type": "agent_message", "text": str(item.get("text") or "")},
                    }
            elif method == "thread/tokenUsage/updated":
                usage = params.get("tokenUsage") or {}
            elif method == "error" and not params.get("willRetry"):
                error = params.get("error") or {}
                said = error.get("message") if isinstance(error, Mapping) else error
                yield {"type": "error", "message": str(said or "")}
            elif method == "turn/completed":
                turn = params.get("turn") or {}
                status = turn.get("status") if isinstance(turn, Mapping) else None
                if status == "completed" and not interrupted:
                    yield {"type": "turn.completed", "usage": _usage(usage)}
                elif interrupted:
                    yield {"type": "turn.cancelled"}
                else:
                    error = (turn.get("error") if isinstance(turn, Mapping) else None) or {}
                    said = error.get("message") if isinstance(error, Mapping) else error
                    yield {
                        "type": "turn.failed",
                        "error": {"message": str(said or f"the turn ended {status}")},
                    }
                connection.used = time.monotonic()
                return
