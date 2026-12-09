"""One framing for every stream: what is written is what is read back, split anywhere."""

from __future__ import annotations

from opscore import sse
from opscore.sse import SseEvent


def test_written_events_read_back_however_the_bytes_are_cut() -> None:
    """Rule: one ``data:`` line per line of text, a blank line after; comments are not
    events. Control: a stream cut mid-line still yields the same events."""
    body = sse.event("json.delta", {"partial": {"a": 1}}) + b": ping\n\n"
    body += sse.encode(SseEvent("done", "one\ntwo"))
    assert body.startswith(b'event: json.delta\ndata: {"partial":{"a":1}}\n\n')
    whole = list(sse.parse([body]))
    cut = list(sse.parse([body[i : i + 3] for i in range(0, len(body), 3)]))
    assert (
        whole
        == cut
        == [SseEvent("json.delta", '{"partial":{"a":1}}'), SseEvent("done", "one\ntwo")]
    )


def test_a_quiet_stream_says_ping() -> None:
    def slow() -> object:
        import time

        time.sleep(0.2)
        yield b"x"

    found = list(sse.heartbeat(slow(), b": ping\n\n", 0.05))  # type: ignore[arg-type]
    assert found[-1] == b"x" and b": ping\n\n" in found


def test_a_consumer_that_stops_stops_the_producer_and_closes_the_source() -> None:
    """Failure: the client goes away after three events; the producer was left blocked on a
    full queue for ever, so the upstream response was never closed. Control: the source's
    ``finally`` runs and the producer thread exits promptly."""
    import threading

    closed = threading.Event()
    produced: list[int] = []

    def source() -> object:
        try:
            for index in range(200):
                produced.append(index)
                yield b"%d" % index
        finally:
            closed.set()

    before = set(threading.enumerate())
    stream = sse.heartbeat(source(), b": ping\n\n", 5.0)  # type: ignore[arg-type]
    assert [next(stream) for _ in range(3)] == [b"0", b"1", b"2"]
    stream.close()
    assert closed.wait(2.0), "the source was never closed"
    for thread in set(threading.enumerate()) - before:
        thread.join(2.0)
        assert not thread.is_alive(), "the producer is still running"
    assert len(produced) < 200


def test_a_producer_blocked_on_a_quiet_upstream_is_released_when_the_client_leaves() -> None:
    """Failure: the stop was only seen inside put, so a producer blocked in ``next(chunks)``
    on a quiet upstream held it until its next chunk. Rule: when the consumer stops,
    ``on_stop`` (the server passes the reply's close) runs at once; it releases the read,
    and the source's ``finally`` runs."""
    import threading

    released = threading.Event()
    closed = threading.Event()

    def quiet() -> object:
        try:
            yield b"first"
            released.wait(30)  # a read that returns only when the response is closed
            if released.is_set():
                raise OSError("the response was closed")
            yield b"late"
        finally:
            closed.set()

    stream = sse.heartbeat(quiet(), b": ping\n\n", 5.0, on_stop=released.set)  # type: ignore[arg-type]
    assert next(stream) == b"first"
    stream.close()
    assert released.is_set(), "on_stop did not run when the consumer stopped"
    assert closed.wait(2.0), "the source was never released"
