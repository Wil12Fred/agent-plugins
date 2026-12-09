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


def client(transport: httpx.BaseTransport | None = None, timeout: float = 600.0) -> httpx.Client:
    return httpx.Client(
        transport=transport,
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers={"accept-encoding": "identity"},
    )


def forward(
    http: httpx.Client, url: str, exchange: Exchange, credentials: Mapping[str, str]
) -> Reply:
    """POST the exchange's body as it is, with its headers and ``credentials`` on top."""
    headers = {**exchange.headers, **credentials, "accept-encoding": "identity"}
    headers.setdefault("content-type", "application/json")
    target = f"{url}?{exchange.query}" if exchange.query else url
    request = http.build_request("POST", target, content=exchange.body, headers=headers)
    try:
        response = http.send(request, stream=True)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise Unreachable(f"{url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"{url}: {exc}", retryable=True) from exc
    kept = tuple(
        (k, v) for k, v in response.headers.items() if k.lower() not in DROPPED_REPLY_HEADERS
    )
    return Reply(
        response.status_code,
        kept,
        _bytes(response),
        _once(response.close),
        lambda: interrupt(response),
    )


def _once(close: Callable[[], None]) -> Callable[[], None]:
    """``close``, made safe to call again and from several threads: it runs once."""
    lock = threading.Lock()
    done = False

    def run() -> None:
        nonlocal done
        with lock:
            if done:
                return
            done = True
        close()

    return run


def interrupt(response: httpx.Response) -> None:
    """Shut the connection under ``response`` down, from any thread: a read blocked on it
    returns (end of stream or an error) in the thread that reads. The response itself is not
    closed here - closing it while another thread reads it is not safe - its reader does.
    A response with no socket of its own (a mock transport) is left alone."""
    stream = response.extensions.get("network_stream")
    get = getattr(stream, "get_extra_info", None)
    found = get("socket") if callable(get) else None
    if isinstance(found, socket.socket):
        with contextlib.suppress(OSError):  # already shut, or closed by its reader
            found.shutdown(socket.SHUT_RDWR)


def _bytes(response: httpx.Response) -> Iterator[bytes]:
    try:
        yield from response.iter_bytes()
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"the stream broke: {exc}", retryable=True) from exc
    finally:
        response.close()


class Releaser:
    """The upstream responses one stream opened, to cut from another thread when its client
    leaves: :func:`opened` adds each to the one :data:`RELEASER` holds in its context."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: list[httpx.Response] = []
        self.released = False

    def add(self, response: httpx.Response) -> None:
        with self._lock:
            self._open.append(response)
            late = self.released
        if late:
            interrupt(response)

    def discard(self, response: httpx.Response) -> None:
        with self._lock:
            if response in self._open:
                self._open.remove(response)

    def release(self) -> None:
        """Safe from any thread: every response still open is interrupted, and any opened
        later is interrupted at once."""
        with self._lock:
            self.released = True
            found = list(self._open)
        for response in found:
            interrupt(response)


RELEASER: ContextVar[Releaser | None] = ContextVar("upstream_releaser", default=None)
"""The releaser of the stream running in this context; a thread that serves the stream
runs in a copy of its context (:func:`opscore.sse.heartbeat` does)."""


def released() -> bool:
    """Whether the stream running in this context was cut because its client left."""
    found = RELEASER.get()
    return found is not None and found.released


@contextmanager
def opened(
    http: httpx.Client, url: str, body: Mapping[str, Any], headers: Mapping[str, str]
) -> Iterator[httpx.Response]:
    """A streaming POST that has answered 2xx, or the failure it is."""
    try:
        with http.stream("POST", url, json=body, headers=dict(headers)) as response:
            if response.status_code >= 400:
                text = response.read().decode("utf-8", errors="replace")
                raise UpstreamFailure(
                    f"{response.status_code}: {reason(text)}",
                    status=response.status_code,
                    retryable=response.status_code in (408, 409, 429)
                    or response.status_code >= 500,
                )
            releaser = RELEASER.get()
            if releaser is not None:
                releaser.add(response)
            try:
                yield response
            finally:
                if releaser is not None:
                    releaser.discard(response)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise Unreachable(f"{url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise UpstreamFailure(f"{url}: {exc}", retryable=True) from exc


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
