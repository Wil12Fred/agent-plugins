"""The HTTP surface, on the standard library's threading server. Loopback, one bearer key.

=====================================================  =========================================
``POST   /v1/apps/<profile>/sessions/<key>/messages``  ``{"text", "context"?, "model"?,
                                                       "effort"?}`` (``effort``: this turn's and
                                                       the key's from then on) -> an
                                                       event stream: ``start {session_id,
                                                       resumed}``, ``status {stage, …}``…
                                                       (the engine's, unchanged),
                                                       ``activity {kind, label, at}``…,
                                                       ``json.delta {partial}``…,
                                                       ``usage`` (with ``context_tokens``
                                                       and ``context_window`` when the engine
                                                       knows them), then ``done {output}``
                                                       (validated) or ``error {code, message,
                                                       retryable}``
``GET    /v1/apps/<profile>/sessions/<key>/turn``      the key's running turn, followed: its
                                                       ``start``, last ``activity`` and last
                                                       ``json.delta`` again, then the rest of
                                                       the stream up to ``done`` or ``error``;
                                                       ``404 no_turn`` when none runs
``POST   /v1/apps/<profile>/sessions/<key>/resume``    ``{"transcript": "<id>" | null,
                                                       "model"?}`` -> ``{"session_id",
                                                       "previous", "model"}``: an earlier
                                                       conversation of the key is its session
                                                       again, or none (a new one next, on
                                                       ``model``)
``GET    /v1/apps/<profile>/models``                   ``{"models": [{id, label, engine,
                                                       available, reason, context_window,
                                                       efforts?}],
                                                       "default"}``
``PUT    /v1/apps/<profile>/presence/<key>``           ``{"online": bool}`` -> ``{"state"}``
``GET    /v1/apps/<profile>/sessions``                 ``{"sessions": [{key, state,
                                                       last_message_at, last_seen_at, …}]}``
``DELETE /v1/apps/<profile>/sessions/<key>/turn``      give the key's turn up (``?turn=``: only
                                                       that one, its stream's ``x-turn``) wherever
                                                       it is:
                                                       ``{"cancelled": bool}`` (false: none);
                                                       its stream ends ``error {code:
                                                       "cancelled"}`` when the engine stops it
``DELETE /v1/apps/<profile>/sessions/<key>``           forget: ``{"state": "none", "forgotten"}``
=====================================================  =========================================

The framing is the one :mod:`opscore.sse` writes: ``event: <name>``, one ``data:`` line of
compact JSON, a blank line; ``: ping`` comments while nothing happens. A refusal before the
stream is an HTTP status with ``{"error": {"code", "message", "retryable"}}``.
"""

from __future__ import annotations

import hmac
import json
import queue
import re
import threading
from collections.abc import Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging import getLogger
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from opscore import sse
from opscore.errors import ConfigError

from app_channel.lifecycle import OWN_EVENTS, Channel, ChannelError, History, Pool, Ticket

_log = getLogger(__name__)
MAX_BODY = 1024 * 1024
PING = b": ping\n\n"
NAME = r"([A-Za-z0-9_.-]+)"
MESSAGES = re.compile(rf"^/v1/apps/{NAME}/sessions/{NAME}/messages$")
RESUME = re.compile(rf"^/v1/apps/{NAME}/sessions/{NAME}/resume$")
TURN = re.compile(rf"^/v1/apps/{NAME}/sessions/{NAME}/turn$")
PRESENCE = re.compile(rf"^/v1/apps/{NAME}/presence/{NAME}$")
SESSIONS = re.compile(rf"^/v1/apps/{NAME}/sessions$")
MODELS = re.compile(rf"^/v1/apps/{NAME}/models$")
SESSION = re.compile(rf"^/v1/apps/{NAME}/sessions/{NAME}$")
_END = object()


def invalid(message: str) -> ChannelError:
    return ChannelError("invalid_request", message, 400)


def turn_events(
    pool: Pool, ticket: Ticket, text: str, context: Any, history: History = None
) -> Iterator[bytes]:
    """The turn's events as SSE bytes. It runs in a thread of its own: a client that goes
    away does not stop it, so the conversation keeps the answer it paid for."""
    box: queue.Queue[Any] = queue.Queue()

    def work() -> None:
        try:
            pool.run(ticket, text, context, lambda n, data: box.put(sse.event(n, data)), history)
        finally:
            box.put(_END)

    threading.Thread(target=work, daemon=True, name=f"turn-{ticket.key}").start()

    def drain() -> Iterator[bytes]:
        while (item := box.get()) is not _END:
            yield item

    return drain()


def watched_events(pool: Pool, key: str) -> tuple[Iterator[bytes], str]:
    """A running turn of ``key`` as SSE bytes, from what it said so far to its end, and the
    turn's id (the stream's ``x-turn``, so that a follower gives up this turn only). Raises
    ``404 no_turn`` before any byte when none runs; a client that goes away stops following,
    never the turn."""
    box: queue.Queue[Any] = queue.Queue()

    def put(name: str, data: Mapping[str, Any]) -> None:
        box.put(sse.event(name, data))
        if name in OWN_EVENTS:
            box.put(_END)

    stop, turn = pool.following(key, put)

    def drain() -> Iterator[bytes]:
        try:
            while (item := box.get()) is not _END:
                yield item
        finally:
            stop()

    return drain(), turn


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: ChannelServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
        _log.debug("%s " + format, self.address_string(), *args)

    def _authorised(self) -> bool:
        bearer = self.headers.get("authorization", "")
        given = bearer[7:].strip() if bearer.lower().startswith("bearer ") else ""
        return bool(given) and hmac.compare_digest(
            given.encode("utf-8"), self.server.key.encode("utf-8")
        )

    def _raw(self) -> bytes:
        try:
            length = int(self.headers.get("content-length", "0"))
        except ValueError:
            raise invalid("content-length is not a number") from None
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            raise ChannelError("invalid_request", "the body is too large", 413)
        return self.rfile.read(length) if length else b""

    @staticmethod
    def _parsed(raw: bytes) -> Any:
        try:
            return json.loads(raw) if raw else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise invalid("the body is not JSON") from None

    def _json(self, status: int, body: Any) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _stream(self, chunks: Iterator[bytes], turn: str = "") -> None:
        self.streaming = True
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        if turn:
            self.send_header("x-turn", turn)
        self.send_header("cache-control", "no-cache")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        try:
            for chunk in sse.heartbeat(chunks, PING, self.server.ping_seconds):
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802 - the base's name
        self._route("GET")

    def do_POST(self) -> None:  # noqa: N802 - the base's name
        self._route("POST")

    def do_PUT(self) -> None:  # noqa: N802 - the base's name
        self._route("PUT")

    def do_DELETE(self) -> None:  # noqa: N802 - the base's name
        self._route("DELETE")

    def _route(self, method: str) -> None:
        path = unquote(urlsplit(self.path).path).rstrip("/")
        self.streaming = False
        try:
            raw = self._raw()
            if not self._authorised():
                raise ChannelError("unauthorized", "missing or wrong channel key", 401)
            self._dispatch(method, path, self._parsed(raw) if method in ("POST", "PUT") else None)
        except ChannelError as exc:
            self._refuse(exc)
        except ConfigError as exc:
            # The routes file cannot serve what was asked (an engine with no launch keys...).
            _log.warning("%s %s: %s", method, path, exc.message)
            message = f"{exc.message} ({exc.detail})" if exc.detail else exc.message
            self._refuse(ChannelError("unconfigured", message, 400))
        except Exception as exc:  # noqa: BLE001 - a broken route answers, it does not reset
            _log.exception("%s %s failed", method, path)
            self._refuse(ChannelError("internal", f"the channel failed: {exc}", 500))

    def _refuse(self, exc: ChannelError) -> None:
        """The error as JSON; once a stream has begun its status is spent, so the connection
        is closed instead."""
        if self.streaming:
            self.close_connection = True
            return
        self._json(exc.status, exc.body())

    def _dispatch(self, method: str, path: str, body: Any) -> None:
        channel = self.server.channel
        if method == "POST" and (found := MESSAGES.match(path)):
            pool = channel.pool(found.group(1))
            text, context, model, history, effort = _message(body)
            ticket = pool.begin(found.group(2), model, effort)
            try:
                chunks = turn_events(pool, ticket, text, context, history)
            except BaseException:
                pool.abandon(ticket)
                raise
            self._stream(chunks, ticket.turn)
        elif method == "GET" and (found := TURN.match(path)):
            self._stream(*watched_events(channel.pool(found.group(1)), found.group(2)))
        elif method == "POST" and (found := RESUME.match(path)):
            expected = 'expected {"transcript": "<id>"} (null: a new conversation, "model"?)'
            if not isinstance(body, dict) or not isinstance(body.get("transcript"), str | None):
                raise invalid(expected)
            if "transcript" not in body or not isinstance(body.get("model"), str | None):
                raise invalid(expected)
            if stray := sorted(set(body) - {"transcript", "model"}):
                raise invalid(f"unknown key {stray[0]!r}")
            pool = channel.pool(found.group(1))
            self._json(200, pool.resume(found.group(2), body["transcript"], body.get("model")))
        elif method == "GET" and (found := MODELS.match(path)):
            self._json(200, channel.pool(found.group(1)).models())
        elif method == "PUT" and (found := PRESENCE.match(path)):
            if not isinstance(body, dict) or not isinstance(body.get("online"), bool):
                raise invalid('expected {"online": true|false}')
            state = channel.pool(found.group(1)).presence(found.group(2), body["online"])
            self._json(200, {"state": state})
        elif method == "GET" and (found := SESSIONS.match(path)):
            self._json(200, {"sessions": channel.pool(found.group(1)).rows()})
        elif method == "DELETE" and (found := TURN.match(path)):
            turn = parse_qs(urlsplit(self.path).query).get("turn", [None])[0]
            pool = channel.pool(found.group(1))
            self._json(200, {"cancelled": pool.cancel(found.group(2), turn)})
        elif method == "DELETE" and (found := SESSION.match(path)):
            forgotten, kept = channel.pool(found.group(1)).forget(found.group(2))
            said = {"state": "none", "forgotten": forgotten}
            self._json(200, {**said, "kept": kept} if kept else said)
        else:
            raise ChannelError("not_found", f"no route {method} {path}", 404)


def _history(raw: Any) -> History:
    """``[{role, content}]``: ``user`` and ``assistant`` in turn, whole exchanges only."""
    if raw is None:
        return None
    expected = 'history: expected [{"role": "user"|"assistant", "content": "..."}, ...]'
    if not isinstance(raw, list):
        raise invalid(expected)
    for at, one in enumerate(raw):
        if not isinstance(one, dict) or set(one) != {"role", "content"}:
            raise invalid(expected)
        if not isinstance(one["content"], str) or not one["content"].strip():
            raise invalid(f"history[{at}]: its content is empty")
        if one["role"] != ("user", "assistant")[at % 2]:
            raise invalid(f"history[{at}]: user and assistant take turns, user first")
    if len(raw) % 2:
        raise invalid("history: it ends with an answer; the new message goes in text")
    return tuple(dict(one) for one in raw)


def _message(body: Any) -> tuple[str, Any, str | None, History, str | None]:
    if not isinstance(body, dict) or not isinstance(body.get("text"), str):
        raise invalid('expected {"text": "...", "context": <any JSON>, "model": "<engine:model>"}')
    if not body["text"].strip():
        raise invalid("text is empty")
    if stray := sorted(set(body) - {"text", "context", "model", "history", "effort"}):
        raise invalid(f"unknown key {stray[0]!r}")
    model = body.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise invalid("model must be an engine:model id")
    effort = body.get("effort")
    if effort is not None and not isinstance(effort, str):
        raise invalid("effort is how long the model thinks, such as low or high")
    return body["text"], body.get("context"), model, _history(body.get("history")), effort


class ChannelServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self, address: tuple[str, int], channel: Channel, key: str, ping_seconds: float = 10.0
    ) -> None:
        self.channel = channel
        self.key = key
        self.ping_seconds = ping_seconds
        super().__init__(address, Handler)


def sweeper(channel: Channel, every: float, stop: threading.Event) -> threading.Thread:
    """Dormant on time even when nobody calls: a thread that sweeps every ``every`` seconds."""

    def loop() -> None:
        while not stop.wait(every):
            try:
                channel.sweep()
            except Exception:  # noqa: BLE001 - one bad sweep must not stop the next
                _log.exception("sweep failed")

    thread = threading.Thread(target=loop, daemon=True, name="sweeper")
    thread.start()
    return thread
