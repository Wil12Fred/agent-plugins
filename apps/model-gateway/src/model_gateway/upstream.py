"""What every HTTP backend does the same way: forward an exchange, open a stream, and turn
transport failures into the ports' :class:`Unreachable` / :class:`UpstreamFailure`.

A backend package may use this instead of writing it again; it names no provider.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from model_gateway.ports import Exchange, Reply, Unreachable, UpstreamFailure

DROPPED_REPLY_HEADERS = frozenset(
    {"content-length", "content-encoding", "transfer-encoding", "connection", "keep-alive"}
)
"""Removed from a reply: the body is re-framed and arrives decoded."""


class Client(httpx.Client):
    """A backend's client, with ``streams`` beside it: the one long-lived client its cuttable
    streams (:class:`Stream`) go through.

    ``streams`` keeps no connection alive, so each stream has a connection of its own that a
    cut can shut down without reaching another request, and the client (its TLS context
    loaded once) outlives every stream. It is built only beside a default transport, from the
    same arguments; with a transport of its own (a socket path, certificates, a proxy,
    retries, a mock) there is no copy that would keep those, so ``streams`` is ``None`` and
    a stream uses the client itself, uncut."""

    def __init__(self, transport: httpx.BaseTransport | None, timeout: float) -> None:
        settings: dict[str, Any] = {
            "timeout": httpx.Timeout(timeout, connect=10.0),
            "headers": {"accept-encoding": "identity"},
        }
        super().__init__(transport=transport, **settings)
        self.streams: httpx.Client | None = (
            httpx.Client(
                limits=httpx.Limits(max_connections=None, max_keepalive_connections=0),
                **settings,
            )
            if transport is None
            else None
        )

    def close(self) -> None:
        try:
            super().close()
        finally:
            if self.streams is not None:
                self.streams.close()


def client(transport: httpx.BaseTransport | None = None, timeout: float = 600.0) -> Client:
    return Client(transport, timeout)


def forward(
    http: httpx.Client, url: str, exchange: Exchange, credentials: Mapping[str, str]
) -> Reply:
    """POST the exchange's body as it is, with its headers and ``credentials`` on top. A
    streamed exchange gets a connection of its own (:class:`Stream`); the others share
    ``http``'s pool."""
    headers = {**exchange.headers, **credentials, "accept-encoding": "identity"}
    headers.setdefault("content-type", "application/json")
    target = f"{url}?{exchange.query}" if exchange.query else url
    own = Stream(http) if exchange.stream else None
    sender = own.client if own is not None else http
    request = sender.build_request("POST", target, content=exchange.body, headers=headers)
    try:
        response = sender.send(request, stream=True)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        if own is not None:
            own.close()
        raise Unreachable(f"{url}: {exc}") from exc
    except httpx.HTTPError as exc:
        if own is not None:
            own.close()
        raise UpstreamFailure(f"{url}: {exc}", retryable=True) from exc
    kept = tuple(
        (k, v) for k, v in response.headers.items() if k.lower() not in DROPPED_REPLY_HEADERS
    )
    if own is None:
        return Reply(response.status_code, kept, _bytes(response, response.close), response.close)
    own.attach(response)
    return Reply(response.status_code, kept, _bytes(response, own.close), own.close, own.interrupt)


def _bytes(response: httpx.Response, close: Callable[[], None]) -> Iterator[bytes]:
    try:
        yield from response.iter_bytes()
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"the stream broke: {exc}", retryable=True) from exc
    finally:
        close()


class Stream:
    """One streamed upstream request on a connection of its own, owned by the stream.

    It goes through ``http.streams`` (:class:`Client`), which shares nothing with ``http``'s
    pool and keeps no connection alive, so cutting it can never reach another request.
    ``interrupt`` may come from any thread while another reads: it shuts this connection's
    socket down at the system level (the plain socket call, never ``SSLSocket.shutdown``,
    which would change TLS state another thread is using), so a read blocked on a quiet
    upstream returns in its own thread - closing the client from here would not wake it.
    The reader then ``close``s, which closes the response and leaves the shared client
    open. Both are idempotent; ``interrupt`` after ``close`` does nothing. A client without
    ``streams`` (a transport of its own, or not built by :func:`client`) has nothing to
    cut: the stream uses it as it is, and neither ``interrupt`` nor a late ``attach`` touches its
    sockets."""

    def __init__(self, http: httpx.Client) -> None:
        self._lock = threading.Lock()
        self._response: httpx.Response | None = None
        self._cut = self._closed = False
        streams = getattr(http, "streams", None)
        self._own = isinstance(streams, httpx.Client)
        self.client: httpx.Client = streams if isinstance(streams, httpx.Client) else http

    def attach(self, response: httpx.Response) -> None:
        with self._lock:
            self._response = response
            late = self._cut and not self._closed
        if late and self._own:
            _shutdown(response)

    def interrupt(self) -> None:
        with self._lock:
            if self._cut or self._closed:
                return
            self._cut = True
            response = self._response
        if response is not None and self._own:
            _shutdown(response)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            response = self._response
        if response is not None:
            response.close()


def _shutdown(response: httpx.Response) -> None:
    stream = response.extensions.get("network_stream")
    get = getattr(stream, "get_extra_info", None)
    found = get("socket") if callable(get) else None
    if isinstance(found, socket.socket):
        with contextlib.suppress(OSError):  # already shut down, or closed by its reader
            socket.socket.shutdown(found, socket.SHUT_RDWR)  # the fd, not the TLS layer


class Releaser:
    """The streams one served request opened, to cut when its client leaves: :func:`opened`
    adds each to the one :data:`RELEASER` holds in its context. A stream released or closed
    already is left alone (:meth:`Stream.interrupt` is idempotent)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._streams: list[Stream] = []
        self.released = False

    def add(self, stream: Stream) -> None:
        with self._lock:
            self._streams.append(stream)
            late = self.released
        if late:
            stream.interrupt()

    def release(self) -> None:
        """Safe from any thread: every stream opened so far is cut, and any opened later
        is cut as soon as it is."""
        with self._lock:
            self.released = True
            found = list(self._streams)
        for stream in found:
            stream.interrupt()


RELEASER: ContextVar[Releaser | None] = ContextVar("upstream_releaser", default=None)
"""The releaser of the request served in this context; a thread that serves its stream
runs in a copy of its context (:func:`opscore.sse.heartbeat` does)."""


def released() -> bool:
    """Whether the request served in this context was cut because its client left."""
    found = RELEASER.get()
    return found is not None and found.released


@contextmanager
def opened(
    http: httpx.Client,
    url: str,
    body: Mapping[str, Any],
    headers: Mapping[str, str],
    cut: Releaser | None = None,
) -> Iterator[httpx.Response]:
    """A streaming POST that has answered 2xx, or the failure it is. When something can cut
    it - the served request's releaser, or ``cut`` - it goes on a connection of its own
    (:class:`Stream`) that each of them is given; otherwise through ``http``'s pool."""
    releaser = RELEASER.get()
    own = Stream(http) if releaser is not None or cut is not None else None
    for one in (releaser, cut):
        if one is not None and own is not None:
            one.add(own)
    sender = own.client if own is not None else http
    try:
        with sender.stream("POST", url, json=body, headers=dict(headers)) as response:
            if own is not None:
                own.attach(response)
            if response.status_code >= 400:
                text = response.read().decode("utf-8", errors="replace")
                raise UpstreamFailure(
                    f"{response.status_code}: {reason(text)}",
                    status=response.status_code,
                    retryable=response.status_code in (408, 409, 429)
                    or response.status_code >= 500,
                )
            yield response
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise Unreachable(f"{url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"{url}: {exc}", retryable=True) from exc
    finally:
        if own is not None:
            own.close()


def reason(text: str) -> str:
    """The message inside an error body, when there is one; the body otherwise."""
    try:
        found = json.loads(text)
    except json.JSONDecodeError:
        return text[:500]
    if isinstance(found, dict):
        error = found.get("error", found)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return str(error["message"])
        if isinstance(error, str):
            return error
    return text[:500]
