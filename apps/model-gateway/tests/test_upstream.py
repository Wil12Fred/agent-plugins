"""Releasing an upstream response from another thread than the one reading it."""

from __future__ import annotations

import threading
from typing import Any

import httpx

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


def test_streams_share_one_long_lived_client(stalling: str) -> None:
    """Failure: every streamed request (and every cuttable turn, each schema retry) built an
    httpx client of its own - a TLS context loaded per turn - and closed it after. Rule: the
    backend's client keeps one ``streams`` client beside it, built once; each stream still
    has a connection of its own (no keep-alive), and closing a stream leaves the client
    open for the next one."""
    http = upstream.client()
    assert isinstance(http, upstream.Client) and http.streams is not None
    exchange = Exchange("messages", "generate", b"{}", {}, True)
    for _ in range(2):
        reply = upstream.forward(http, stalling + "/full", exchange, {})
        assert b"lo" in b"".join(reply.chunks)
        assert not http.streams.is_closed
    assert upstream.Stream(http).client is upstream.Stream(http).client is http.streams
    http.close()
    assert http.streams.is_closed


def test_a_turn_nothing_can_cut_uses_the_pool(monkeypatch: Any) -> None:
    """Failure: ``opened`` gave every turn a private connection, also a non-streamed contract
    call that no releaser would ever cut. Rule: a private connection only when a releaser
    (the served request's, or ``cut``) can cut it; otherwise the backend's own pool."""
    made: list[upstream.Stream] = []
    real = upstream.Stream

    def spy(http: httpx.Client) -> upstream.Stream:
        made.append(real(http))
        return made[-1]

    monkeypatch.setattr(upstream, "Stream", spy)
    http = upstream.client(httpx.MockTransport(lambda r: httpx.Response(200, content=b"x")))
    with upstream.opened(http, "http://up.test/x", {}, {}) as response:
        assert response.read() == b"x"
    assert made == []
    cut = upstream.Releaser()
    with upstream.opened(http, "http://up.test/x", {}, {}, cut=cut) as response:
        response.read()
    token = upstream.RELEASER.set(upstream.Releaser())
    try:
        with upstream.opened(http, "http://up.test/x", {}, {}) as response:
            response.read()
    finally:
        upstream.RELEASER.reset(token)
    assert len(made) == 2


def test_a_transport_of_its_own_is_kept_for_streams(stalling: str) -> None:
    """Failure: a stream copied only the timeout and headers of the backend's client and
    sent through a new default transport, dropping what the configured one carried (a
    socket path, certificates, a proxy, retries). Rule: with a transport of its own, a
    stream goes through the backend's client itself."""
    seen: list[str] = []

    class Recording(httpx.HTTPTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            seen.append(request.url.path)
            return super().handle_request(request)

    http = upstream.client(Recording(retries=1))
    assert http.streams is None
    exchange = Exchange("messages", "generate", b"{}", {}, True)
    reply = upstream.forward(http, stalling + "/full", exchange, {})
    assert b"lo" in b"".join(reply.chunks)
    with upstream.opened(http, stalling + "/full", {}, {}, cut=upstream.Releaser()) as response:
        response.read()
    assert seen == ["/full", "/full"]
    http.close()


def test_a_late_interrupt_never_cuts_a_socket_it_does_not_own(monkeypatch: Any) -> None:
    """Failure: ``attach`` after an ``interrupt`` shut the response's socket down without
    asking whether the stream owned its connection (``interrupt`` did ask), so through a
    transport of its own a late cut could reach a pooled socket. Rule: neither touches a
    socket the stream does not own."""
    shut: list[Any] = []
    monkeypatch.setattr(upstream, "_shutdown", shut.append)
    pooled = upstream.client(httpx.MockTransport(lambda r: httpx.Response(200)))
    stream = upstream.Stream(pooled)
    stream.interrupt()
    stream.attach(httpx.Response(200))
    assert shut == []
    owned = upstream.Stream(upstream.client())
    owned.interrupt()
    owned.attach(httpx.Response(200))
    assert len(shut) == 1
