"""Server-sent events: read them from byte chunks, write them, keep a stream alive.

One framing for every product that streams over HTTP here: ``event: <name>``, one ``data:``
line per line of text, a blank line; comment lines (``: ping``) are not events.
"""

from __future__ import annotations

import contextvars
import json
import queue
import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from logging import getLogger
from typing import Any

_log = getLogger(__name__)


@dataclass(frozen=True)
class SseEvent:
    """One server-sent event, its data still text."""

    event: str
    data: str


def parse(chunks: Iterable[bytes]) -> Iterator[SseEvent]:
    """Events out of a byte stream, split anywhere. Comments (``: ping``) are not events.

    An event without an ``event:`` line is named ``message``, as the format says.
    """
    buffer = b""
    name, data = "", list[str]()
    for chunk in chunks:
        buffer += chunk
        while True:
            cut = _line_end(buffer)
            if cut is None:
                break
            raw, buffer = buffer[: cut[0]], buffer[cut[1] :]
            line = raw.decode("utf-8", errors="replace")
            if not line:
                if data or name:
                    yield SseEvent(name or "message", "\n".join(data))
                name, data = "", []
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)
    if data:
        yield SseEvent(name or "message", "\n".join(data))


def _line_end(buffer: bytes) -> tuple[int, int] | None:
    for index, byte in enumerate(buffer):
        if byte == 0x0A:
            return index, index + 1
        if byte == 0x0D:
            if index + 1 == len(buffer):
                return None  # might be the first half of \r\n
            return index, index + (2 if buffer[index + 1] == 0x0A else 1)
    return None


def encode(event: SseEvent) -> bytes:
    lines = [f"event: {event.event}"] + [f"data: {line}" for line in event.data.split("\n")]
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def event(name: str, data: Any) -> bytes:
    """``event: <name>`` and one line of compact JSON, as the contract writes them."""
    return encode(SseEvent(name, json.dumps(data, separators=(",", ":"), ensure_ascii=False)))


_DONE = object()


def heartbeat(
    chunks: Iterator[bytes],
    ping: bytes,
    every: float,
    on_stop: Callable[[], object] | None = None,
) -> Iterator[bytes]:
    """``chunks``, with ``ping`` written whenever nothing came for ``every`` seconds.

    A client's idle timeout counts on the stream saying something while a model thinks. The
    producer runs in a thread; an exception it raises is raised here, in the consumer. When the
    consumer stops (the client went away, the generator was closed) the producer stops too and
    closes ``chunks``, so an upstream response is released and its ``finally`` runs.

    A producer blocked in ``next(chunks)`` on a quiet upstream sees the stop only when its
    next chunk comes; ``on_stop`` is called at once, from the consumer's thread, when the
    consumer stops before the stream ended, so the read is released now. It runs while the
    producer may be inside that read: it must be safe from another thread (shut the
    connection down; never close a response another thread reads). The read then fails or
    ends in the producer, which sees the stop and exits without a word.
    """
    box: queue.Queue[Any] = queue.Queue(maxsize=64)
    stop = threading.Event()

    def put(item: Any) -> bool:
        while not stop.is_set():
            try:
                box.put(item, timeout=0.05)
                return True
            except queue.Full:
                continue
        return False

    def produce() -> None:
        try:
            for chunk in chunks:
                if not put(chunk):
                    break
            else:
                put(_DONE)
        except BaseException as exc:  # noqa: BLE001 - handed to the consumer
            if not stop.is_set():  # after a stop, the error is the interrupted read: quiet
                put(exc)
        finally:
            close = getattr(chunks, "close", None)
            if stop.is_set() and callable(close):
                close()

    # The producer runs in a copy of this context, so what the caller set for its stream
    # (a releaser of the upstream it opens) holds there too.
    context = contextvars.copy_context()
    threading.Thread(target=context.run, args=(produce,), daemon=True).start()
    ended = False
    try:
        while True:
            try:
                item = box.get(timeout=every)
            except queue.Empty:
                yield ping
                continue
            if item is _DONE:
                ended = True
                return
            if isinstance(item, BaseException):
                ended = True
                raise item
            yield item
    finally:
        stop.set()
        if on_stop is not None and not ended:
            try:
                on_stop()
            except Exception:  # noqa: BLE001 - the client is gone; closing is best effort
                _log.warning("closing the upstream of a stopped stream failed", exc_info=True)
