"""The HTTP surface: the key, health, and the coding agent's frontend over a real socket."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import KEY, FakeBackend, make_gateway

from model_gateway import sse
from model_gateway.ports import Profile, Reply, SseEvent, Translated

AUTH = {"authorization": f"Bearer {KEY}"}
UPSTREAM_SSE = (
    b'event: message_start\ndata: {"type":"message_start","message":{"usage":'
    b'{"input_tokens":11,"output_tokens":1}}}\n\n'
    b'event: ping\ndata: {"type": "ping"}\n\n'
    b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    b'"delta":{"type":"text_delta","text":"hi"}}\n\n'
    b'event: message_delta\ndata: {"type":"message_delta","usage":{"output_tokens":7}}\n\n'
    b'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)


def _rows(tmp_path: Path) -> list[dict[str, Any]]:
    log = tmp_path / "usage.jsonl"
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer wrong"}, {"x-api-key": "no"}])
def test_every_route_needs_the_key(
    headers: dict[str, str], serve: Callable[..., str], tmp_path: Path
) -> None:
    """Rule: no key or a wrong one is 401 and nothing else, on every route."""
    base = serve(make_gateway(tmp_path, FakeBackend([]), active="local"))
    health = httpx.get(base + "/v1/health", headers=headers)
    assert health.status_code == 401
    assert health.json() == {
        "error": {
            "code": "unauthorized",
            "message": "missing or wrong gateway key",
            "retryable": False,
        }
    }
    messages = httpx.post(base + "/v1/messages", headers=headers, json={})
    assert messages.status_code == 401
    assert messages.json()["error"]["type"] == "authentication_error"


def test_health_lists_the_profiles(serve: Callable[..., str], tmp_path: Path) -> None:
    """Control: with the key (bearer or x-api-key) health answers the contract's shape."""
    base = serve(make_gateway(tmp_path, FakeBackend([])))
    for headers in (AUTH, {"x-api-key": KEY}):
        found = httpx.get(base + "/v1/health", headers=headers).json()
        assert found == {
            "ok": True,
            "version": "1",
            "profiles": [
                {
                    "name": "local",
                    "backend": "fake",
                    "model": "fake-model",
                    "structured": True,
                    "streaming": True,
                    "context_window": None,
                }
            ],
        }


def test_health_says_a_profile_s_context_window(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule (v1.2): a backend that can say its model's context window has it in health."""
    backend = FakeBackend([])
    backend.window = 131072
    base = serve(make_gateway(tmp_path, backend))
    found = httpx.get(base + "/v1/health", headers=AUTH).json()
    assert found["profiles"][0]["context_window"] == 131072


def test_messages_pass_through_byte_for_byte(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: to a backend that speaks the format, the body and the client's own headers go
    unchanged (credentials and hop-by-hop removed); the reply comes back unchanged, pings
    included; usage is read on the side."""
    backend = FakeBackend([])
    backend.reply = Reply(200, (("content-type", "text/event-stream"),), [UPSTREAM_SSE])
    base = serve(make_gateway(tmp_path, backend))
    raw = b'{"model":"fake-model","stream":true,"messages":[],"unknown_field":{"x":1}}'
    headers = {
        **AUTH,
        "version-header": "2023-06-01",
        "beta-header": "a,b",
        "content-type": "application/json",
    }
    with httpx.stream(
        "POST", base + "/profiles/local/v1/messages?beta=true", content=raw, headers=headers
    ) as response:
        body = response.read()
    assert body == UPSTREAM_SSE
    sent = backend.exchanges[0]
    assert sent.body == raw and sent.stream and sent.query == "beta=true"
    assert sent.headers["version-header"] == "2023-06-01" and sent.headers["beta-header"] == "a,b"
    assert "authorization" not in sent.headers and "host" not in sent.headers
    [row] = _rows(tmp_path)
    assert row["input_tokens"] == 11 and row["output_tokens"] == 7 and row["status"] == "ok"


def test_an_upstream_error_is_returned_unchanged(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: the client's retry logic matches upstream wording; the gateway keeps it."""
    error = b'{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}'
    backend = FakeBackend([])
    backend.reply = Reply(529, (("content-type", "application/json"),), [error])
    base = serve(make_gateway(tmp_path, backend, active="local"))
    response = httpx.post(
        base + "/v1/messages", headers=AUTH, content=b'{"model":"fake-model","messages":[]}'
    )
    assert response.status_code == 529 and response.content == error


def test_an_unknown_model_lands_on_the_profile_model(
    serve: Callable[..., str], tmp_path: Path
) -> None:
    """Rule: a background call naming a model the profile does not know goes to a real model,
    and the log says what was asked; a tier name maps to its model."""
    backend = FakeBackend([])
    backend.reply = Reply(200, (("content-type", "application/json"),), [b'{"usage":{}}'])
    profile = Profile("local", "fake", "big", tiers={"small": "tiny"})
    base = serve(make_gateway(tmp_path, backend, profiles={"local": profile}, active="local"))
    for asked in ("some-client-default", "small", "tiny"):
        httpx.post(base + "/v1/messages", headers=AUTH, json={"model": asked, "messages": []})
    sent = [json.loads(e.body)["model"] for e in backend.exchanges]
    assert sent == ["big", "tiny", "tiny"]
    assert [r.get("model_asked") for r in _rows(tmp_path)] == ["some-client-default", "small", None]


def test_models_lists_the_profile(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: /v1/models answers from the profile, for the client's discovery switch."""
    profile = Profile("local", "fake", "big", tiers={"small": "tiny"})
    base = serve(make_gateway(tmp_path, FakeBackend([]), profiles={"local": profile}))
    found = httpx.get(base + "/profiles/local/v1/models", headers=AUTH).json()
    assert [m["id"] for m in found["data"]] == ["big", "tiny"] and found["has_more"] is False


def test_no_active_profile_is_refused_by_name(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: /v1/messages without a profile says how to pick one; it never guesses."""
    base = serve(make_gateway(tmp_path, FakeBackend([])))
    found = httpx.post(base + "/v1/messages", headers=AUTH, json={"messages": []})
    assert found.status_code == 404 and "--profile" in found.json()["error"]["message"]


def test_a_profile_describes_itself(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: a launcher learns the tiers and whether the path is translated."""
    profile = Profile("local", "fake", "big", tiers={"large": "big", "small": "tiny"})
    base = serve(make_gateway(tmp_path, FakeBackend([]), profiles={"local": profile}))
    found = httpx.get(base + "/profiles/local", headers=AUTH).json()
    assert found["tiers"] == {"large": "big", "small": "tiny"}
    assert found["translated"] is False and found["full_fidelity"] is False


class Upper:
    """A translator from ``messages`` to ``shout``: enough to prove the frontend's wiring."""

    source = "messages"
    target = "shout"

    def request(
        self, body: Mapping[str, Any], headers: Mapping[str, str], model: str
    ) -> Translated:
        if body.get("refuse"):
            raise ValueError("unsupported content part: x")
        dropped = tuple(k for k in body if k not in {"model", "messages", "stream"})
        return Translated({"m": model, "s": body.get("stream", False)}, dropped, "STATE")

    def stream(self, events: Iterable[SseEvent], state: Any) -> Iterator[SseEvent]:
        assert state == "STATE"
        yield SseEvent(
            "message_start",
            '{"type":"message_start","message":{"usage":{"input_tokens":3,"output_tokens":0}}}',
        )
        for event in events:
            yield SseEvent("content_block_delta", json.dumps({"text": event.data.upper()}))
        yield SseEvent("message_delta", '{"type":"message_delta","usage":{"output_tokens":2}}')

    def response(self, body: Mapping[str, Any], state: Any) -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": str(body["t"]).upper()}],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }

    def error(self, status: int, body: bytes) -> dict[str, Any]:
        return {"type": "error", "error": {"type": "api_error", "message": body.decode()}}


def test_a_translated_stream_is_converted_and_drops_are_logged(
    serve: Callable[..., str], tmp_path: Path
) -> None:
    """Rule: a backend in another format is reached through the translator; what it drops
    appears in the usage log, never silently."""
    backend = FakeBackend([], formats=frozenset({"shout"}))
    backend.reply = Reply(
        200,
        (("content-type", "text/event-stream"),),
        [b"event: x\ndata: a\n\n", b"event: x\ndata: b\n\n"],
    )
    base = serve(make_gateway(tmp_path, backend, translators=[Upper()], active="local"))
    body = {"model": "fake-model", "stream": True, "messages": [], "cache_hint": 1}
    with httpx.stream("POST", base + "/v1/messages", headers=AUTH, json=body) as response:
        text = response.read()
    events = list(sse.parse([text]))
    assert [json.loads(e.data).get("text") for e in events[1:3]] == ["A", "B"]
    assert json.loads(backend.exchanges[0].body) == {"m": "fake-model", "s": True}
    assert backend.exchanges[0].format == "shout" and backend.exchanges[0].headers == {}
    [row] = _rows(tmp_path)
    assert row["dropped"] == ["cache_hint"] and row["output_tokens"] == 2


class FailingUpper(Upper):
    """A translated stream that ends in an error event, as a failed upstream response does."""

    def stream(self, events: Iterable[SseEvent], state: Any) -> Iterator[SseEvent]:
        list(events)
        yield SseEvent(
            "message_start",
            '{"type":"message_start","message":{"usage":{"input_tokens":3,"output_tokens":0}}}',
        )
        yield SseEvent("error", '{"type":"error","error":{"type":"api_error","message":"boom"}}')


def test_a_translated_stream_that_ends_in_an_error_is_logged_as_failed(
    serve: Callable[..., str], tmp_path: Path
) -> None:
    """Failure: a translated stream that ended in an error event was logged ``ok``. Rule: the
    usage row says the stream failed, and the client sees the error event."""
    backend = FakeBackend([], formats=frozenset({"shout"}))
    backend.reply = Reply(200, (("content-type", "text/event-stream"),), [b"event: x\ndata: a\n\n"])
    base = serve(make_gateway(tmp_path, backend, translators=[FailingUpper()], active="local"))
    body = {"model": "fake-model", "stream": True, "messages": []}
    with httpx.stream("POST", base + "/v1/messages", headers=AUTH, json=body) as response:
        text = response.read()
    assert [e.event for e in sse.parse([text])][-1] == "error"
    [row] = _rows(tmp_path)
    assert row["status"] == "stream_error" and row["input_tokens"] == 3


def test_a_client_that_leaves_a_quiet_stream_closes_the_upstream_at_once(
    serve: Callable[..., str], tmp_path: Path
) -> None:
    """Failure: a client that left while the upstream was quiet (a model thinking) was
    noticed only at the upstream's next chunk, so the upstream response stayed open. Rule:
    the reply is closed as soon as the stream notices the client is gone (its next ping)."""
    import threading

    released = threading.Event()

    def upstream() -> Iterator[bytes]:
        yield b"event: x\ndata: a\n\n"
        released.wait(30)  # a read that returns only when the response is closed
        yield b"event: x\ndata: b\n\n"

    backend = FakeBackend([], formats=frozenset({"shout"}))
    backend.reply = Reply(
        200, (("content-type", "text/event-stream"),), upstream(), interrupt=released.set
    )
    gateway = make_gateway(tmp_path, backend, translators=[Upper()], active="local")
    gateway.ping_seconds = 0.05
    base = serve(gateway)
    body = {"model": "fake-model", "stream": True, "messages": []}
    with httpx.stream("POST", base + "/v1/messages", headers=AUTH, json=body) as response:
        next(response.iter_bytes())
    assert released.wait(3.0), "the upstream reply was not closed when the client left"


def test_a_client_that_leaves_a_quiet_contract_stream_is_counted_at_once(
    serve: Callable[..., str], stalling: str, tmp_path: Path
) -> None:
    """Failure: /v1/chat and /v1/tasks streamed through heartbeat with no on_stop, through a
    generator expression whose close never reached service._stream, so a client that left
    while the model thought kept the upstream open and its usage row waited (or was lost).
    Rule: the upstream is cut as soon as the stream notices, and the row is written with
    status ``client_closed``."""
    import time

    from model_gateway import upstream

    class Relay(FakeBackend):
        def turn(self, turn: Any) -> Iterator[Any]:
            from model_gateway.ports import TextDelta

            http = upstream.client()
            with upstream.opened(http, stalling + "/v1/messages", {}, {}) as response:
                for event in sse.parse(response.iter_bytes()):
                    yield TextDelta(json.loads(event.data)["text"])

    gateway = make_gateway(tmp_path, Relay([]))
    gateway.ping_seconds = 0.05
    base = serve(gateway)
    body = {"profile": "local", "messages": [{"role": "user", "content": "hi"}], "stream": True}
    with httpx.stream("POST", base + "/v1/chat", headers=AUTH, json=body) as response:
        seen = b""
        for chunk in response.iter_bytes():
            seen += chunk
            if b"text.delta" in seen:
                break
    deadline = time.monotonic() + 3.0
    while not _rows(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.02)
    [row] = _rows(tmp_path)
    assert row["status"] == "client_closed"


def test_a_translated_backend_cannot_count(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: count_tokens without a counting backend is 404, so the client estimates."""
    backend = FakeBackend([], formats=frozenset({"shout"}))
    base = serve(make_gateway(tmp_path, backend, translators=[Upper()], active="local"))
    found = httpx.post(base + "/v1/messages/count_tokens", headers=AUTH, json={"messages": []})
    assert found.status_code == 404


def test_no_translator_is_a_named_refusal(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: a profile whose backend has no path from the frontend format is refused, saying
    which translator is missing."""
    backend = FakeBackend([], formats=frozenset({"shout"}))
    base = serve(make_gateway(tmp_path, backend, active="local"))
    found = httpx.post(base + "/v1/messages", headers=AUTH, json={"messages": []})
    assert found.status_code == 500 and "no installed translator" in found.text


def test_a_contract_stream_over_http(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: the contract's stream is text/event-stream, one-line JSON per event."""
    backend = FakeBackend([[{"text": "a"}, {"stop": "end"}]])
    base = serve(make_gateway(tmp_path, backend))
    body = {"profile": "local", "stream": True, "messages": [{"role": "user", "content": "x"}]}
    response = httpx.post(base + "/v1/chat", headers=AUTH, json=body)
    assert response.headers["content-type"] == "text/event-stream"
    assert [e.event for e in sse.parse([response.content])] == [
        "start",
        "text.delta",
        "usage",
        "done",
    ]


def test_a_translator_refusal_is_a_400(serve: Callable[..., str], tmp_path: Path) -> None:
    """Rule: what the target cannot carry at all is refused, not sent with a hole in it."""
    backend = FakeBackend([], formats=frozenset({"shout"}))
    base = serve(make_gateway(tmp_path, backend, translators=[Upper()], active="local"))
    found = httpx.post(base + "/v1/messages", headers=AUTH, json={"refuse": True})
    assert found.status_code == 400 and "unsupported" in found.text and not backend.exchanges


@pytest.mark.parametrize("path", ["/v1/chat", "/v1/tasks"])
def test_both_contract_streams_carry_status(
    path: str, serve: Callable[..., str], tmp_path: Path
) -> None:
    """Rule (v1.1): `status` is an SSE event of /v1/chat and /v1/tasks streams alike, after
    `start`; an answer read whole leaves it out and keeps the timings in its body."""
    attempt = [
        {"status": ["prompt", {"messages": 1}]},
        {"status": ["generating", {"tokens": 1}]},
        {"text": '{"answer": 1}'},
        {"timings": [0, 5, 7]},
        {"stop": "end"},
    ]
    schema = {"type": "object", "properties": {"answer": {"type": "integer"}}}
    body: dict[str, Any] = (
        {"profile": "local", "messages": [{"role": "user", "content": "hi"}]}
        if path == "/v1/chat"
        else {"profile": "local", "instructions": "x", "input": "y", "schema": schema}
    )
    base = serve(make_gateway(tmp_path / "s", FakeBackend([list(attempt)])))
    text = httpx.post(base + path, headers=AUTH, json={**body, "stream": True}).text
    said = list(sse.parse([text.encode()]))
    assert [e.event for e in said][:3] == ["start", "status", "status"]
    stages = [json.loads(e.data)["stage"] for e in said if e.event == "status"]
    assert stages == ["prompt", "generating"]
    base = serve(make_gateway(tmp_path / "w", FakeBackend([list(attempt)])))
    whole = httpx.post(base + path, headers=AUTH, json=body).json()
    assert whole["timings"] == {"load_ms": 0, "prompt_ms": 5, "generate_ms": 7}
