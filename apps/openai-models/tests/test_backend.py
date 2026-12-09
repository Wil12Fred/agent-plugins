"""The backend against a recorded Responses API (``httpx.MockTransport``): no network."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from model_gateway.ports import (
    Exchange,
    Message,
    Profile,
    Status,
    Stop,
    TextDelta,
    Turn,
    Unreachable,
    UpstreamFailure,
    Usage,
)
from opscore.errors import ConfigError

from openai_models import backend
from openai_models.backend import Kind

KEY = "sk-placeholder-not-a-key"
ENV = {"TEST_RESPONSES_KEY": KEY}


def profile(**options: Any) -> Profile:
    return Profile(
        "p", "openai", "test-model", options={"key_env": "TEST_RESPONSES_KEY", **options}
    )


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def opened(handler: Callable[[httpx.Request], httpx.Response]) -> backend.OpenAIBackend:
    kind = Kind()
    kind.transport = httpx.MockTransport(handler)
    found = kind.open(profile(), ENV)
    assert isinstance(found, backend.OpenAIBackend)
    return found


def turn(schema: dict[str, Any] | None = None) -> Turn:
    return Turn("test-model", "be brief", (Message("user", "hi"),), 64, schema)


COMPLETED = {
    "type": "response.completed",
    "response": {"usage": {"input_tokens": 7, "output_tokens": 3}},
}


def test_open_refuses_without_key_env_or_its_value() -> None:
    """Rule: no default key variable and no default key; each refusal names the fix."""
    with pytest.raises(ConfigError, match="key_env is required"):
        Kind().open(Profile("p", "openai", "m"), ENV)
    with pytest.raises(ConfigError, match="set TEST_RESPONSES_KEY"):
        Kind().open(profile(), {})
    with pytest.raises(ConfigError, match="unknown keys"):
        Kind().open(profile(colour="red"), ENV)
    with pytest.raises(ConfigError, match="set NOT_SET_URL"):
        Kind().open(profile(base_url_env="NOT_SET_URL"), ENV)


def test_open_uses_the_public_host_unless_told_otherwise() -> None:
    """Control: a configured key opens; the base URL is the public one or the variable's."""
    found = Kind().open(profile(), ENV)
    assert isinstance(found, backend.OpenAIBackend)
    assert found.base_url == backend.PUBLIC_BASE_URL
    other = Kind().open(profile(base_url_env="ALT_URL"), {**ENV, "ALT_URL": "http://127.0.0.1:9/"})
    assert isinstance(other, backend.OpenAIBackend)
    assert other.base_url == "http://127.0.0.1:9"


def test_turn_streams_text_usage_and_end() -> None:
    """Rule: text deltas, usage and the stop reason come out as neutral events, and the
    request carries the system text as instructions, the key as a bearer token. Contract
    v1.1: one `prompt` status first, once the API answered."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = sse(
            {"type": "response.output_text.delta", "delta": "Hel"},
            {"type": "response.output_text.delta", "delta": "lo"},
            COMPLETED,
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    events = list(opened(handler).turn(turn()))
    assert events == [
        Status("prompt"),
        TextDelta("Hel"),
        TextDelta("lo"),
        Usage(7, 3),
        Stop("end"),
    ]
    sent = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/responses"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert sent["instructions"] == "be brief"
    assert sent["input"] == [{"role": "user", "content": "hi"}]
    assert sent["max_output_tokens"] == 64 and sent["stream"] is True
    assert "text" not in sent


def test_turn_forces_a_schema_strictly_only_when_it_can() -> None:
    """Rule: a schema goes as a json_schema text format; strict only for a schema strict mode
    accepts (closed objects, every property required)."""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, content=sse(COMPLETED))

    closed = {
        "type": "object",
        "properties": {"a": {"type": "string"}},
        "required": ["a"],
        "additionalProperties": False,
    }
    loose = {"type": "object", "properties": {"a": {"type": "string"}}}
    found = opened(handler)
    list(found.turn(turn(closed)))
    list(found.turn(turn(loose)))
    assert bodies[0]["text"]["format"]["type"] == "json_schema"
    assert bodies[0]["text"]["format"]["schema"] == closed
    assert bodies[0]["text"]["format"]["strict"] is True
    assert bodies[1]["text"]["format"]["strict"] is False


def test_refusal_and_max_tokens_are_stop_reasons() -> None:
    """Rule: a refusal delta ends in Stop("refusal"); an answer cut at the limit in
    Stop("max_tokens")."""

    def refusing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=sse({"type": "response.refusal.delta", "delta": "no"}, COMPLETED)
        )

    def cut(request: httpx.Request) -> httpx.Response:
        incomplete = {
            "type": "response.incomplete",
            "response": {
                "incomplete_details": {"reason": "max_output_tokens"},
                "usage": {"input_tokens": 1, "output_tokens": 64},
            },
        }
        return httpx.Response(200, content=sse(incomplete))

    assert list(opened(refusing).turn(turn()))[-1] == Stop("refusal")
    assert list(opened(cut).turn(turn()))[-1] == Stop("max_tokens")


def test_failures_are_typed() -> None:
    """Rule: a refused connection is Unreachable; an error status or a failed response is an
    UpstreamFailure with its reason, retryable for 429 and 5xx only."""

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    def bad(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "bad schema"}})

    def failed(request: httpx.Request) -> httpx.Response:
        event = {"type": "response.failed", "response": {"error": {"message": "it broke"}}}
        return httpx.Response(200, content=sse(event))

    with pytest.raises(Unreachable):
        next(iter(opened(down).turn(turn())))
    with pytest.raises(UpstreamFailure, match="slow down") as limit:
        list(opened(limited).turn(turn()))
    assert limit.value.retryable and limit.value.status == 429
    with pytest.raises(UpstreamFailure, match="bad schema") as rejected:
        list(opened(bad).turn(turn()))
    assert not rejected.value.retryable
    with pytest.raises(UpstreamFailure, match="it broke"):
        list(opened(failed).turn(turn()))


def test_no_network_call_before_the_first_event_is_asked_for() -> None:
    """Rule: turn() is lazy, so the gateway decides when a failure is still an HTTP status."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=sse(COMPLETED))

    events: Iterator[Any] = opened(handler).turn(turn())
    assert calls == []
    next(events)
    assert calls == [1]


def test_send_forwards_bytes_and_returns_the_reply() -> None:
    """Rule: an exchange is posted as it is, the gateway's credential replaced by the key,
    and the reply streams back without its framing headers."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, content=b"event: x\ndata: {}\n\n", headers={"content-type": "text/event-stream"}
        )

    body = b'{"model":"test-model","input":[],"stream":true}'
    reply = opened(handler).send(
        Exchange("responses", "generate", body, {"x-trace": "t1"}, stream=True)
    )
    assert reply.status == 200
    assert reply.read() == b"event: x\ndata: {}\n\n"
    assert seen[0].content == body
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert seen[0].headers["x-trace"] == "t1"
    assert all(k.lower() != "content-length" for k, _ in reply.headers)


def test_send_cannot_count_tokens() -> None:
    """Rule: count_tokens is a 404, so the client falls back to its estimate (control: the
    network is not touched)."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call expected")

    reply = opened(handler).send(Exchange("responses", "count_tokens", b"{}", {}, stream=False))
    assert reply.status == 404
