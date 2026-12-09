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
