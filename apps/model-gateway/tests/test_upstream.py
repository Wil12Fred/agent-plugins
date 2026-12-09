"""Releasing an upstream response from another thread than the one reading it."""

from __future__ import annotations

import threading

from model_gateway import upstream
from model_gateway.ports import Exchange


def test_an_interrupted_reply_frees_a_read_blocked_in_another_thread(stalling: str) -> None:
    """Failure: on_stop was the reply's close, run on the consumer thread while the producer
    was inside a read of the same response - not thread-safe, and the reader's own finally
    closed it again. Rule: ``interrupt`` shuts the connection down so the blocked read
    returns at once in its own thread, which then closes the response; ``close`` may be
    called any number of times, from any thread."""
    http = upstream.client()
    exchange = Exchange("messages", "generate", b"{}", {}, True)
    reply = upstream.forward(http, stalling + "/v1/messages", exchange, {})
    chunks = iter(reply.chunks)
    assert b"hel" in next(chunks)
    ended = threading.Event()
    failures: list[BaseException] = []

    def read() -> None:
        try:
            for _ in chunks:
                pass
        except Exception as exc:  # noqa: BLE001 - what the read ended with
            failures.append(exc)
        finally:
            ended.set()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    assert not ended.wait(0.2), "the upstream is quiet: the read is blocked"
    reply.interrupt()
    reply.interrupt()
    assert ended.wait(3.0), "the blocked read was not released"
    closers = [threading.Thread(target=reply.close) for _ in range(4)]
    for closer in closers:
        closer.start()
    for closer in closers:
        closer.join(2.0)
    reply.close()
    http.close()


def test_a_late_interrupt_never_touches_another_request(stalling: str) -> None:
    """Failure: interrupt shut the socket under a response down; once that response was read
    and its connection went back to the pool, a later request on the same backend reused the
    socket, and a late interrupt of the first cut the second. Rule: a streamed request has a
    connection of its own; interrupting it after a full read does nothing, and a concurrent
    stream on the same backend completes."""
    http = upstream.client()
    exchange = Exchange("messages", "generate", b"{}", {}, True)
    first = upstream.forward(http, stalling + "/full", exchange, {})
    assert b"lo" in b"".join(first.chunks)  # read whole: its connection is done with
    second = upstream.forward(http, stalling + "/slow", exchange, {})
    chunks = iter(second.chunks)
    assert b"hel" in next(chunks)
    first.interrupt()  # late: after its full read
    first.close()
    assert b"lo" in b"".join(chunks), "a concurrent stream was cut by another's interrupt"
    second.interrupt()
    http.close()
