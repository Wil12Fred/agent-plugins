"""The Messages API backend against a mock server; a live round trip only with a key."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from model_gateway import service
from model_gateway.gateway import Gateway
from model_gateway.ports import (
    Message,
    Profile,
    Status,
    Stop,
    TextDelta,
    Turn,
    UpstreamFailure,
    Usage,
)
from model_gateway.server import GatewayServer
from model_gateway.usage import Ledger
from opscore.errors import ConfigError

from anthropic_models.backend import Kind, compilable, forceable

KEY_ENV = "TEST_MESSAGES_KEY"
PROFILE = Profile("vendor", "anthropic", "model-a", options={"key_env": KEY_ENV})
ENV = {KEY_ENV: "sk-test-placeholder"}
SCHEMA = {
    "type": "object",
    "properties": {
        "n": {"type": "integer", "minimum": 0},
        "why": {"type": "string", "maxLength": 80},
    },
    "required": ["n", "why"],
}
# A recorded stream, shaped as the public streaming documentation shows it.
STREAM = (
    b'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_1",'
    b'"type":"message","role":"assistant","content":[],"model":"model-a",'
    b'"usage":{"input_tokens":25,"output_tokens":1}}}\n\n'
    b'event: content_block_start\ndata: {"type":"content_block_start","index":0,'
    b'"content_block":{"type":"text","text":""}}\n\n'
    b'event: ping\ndata: {"type": "ping"}\n\n'
    b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    b'"delta":{"type":"text_delta","text":"{\\"n\\": 4, "}}\n\n'
    b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,'
    b'"delta":{"type":"text_delta","text":"\\"why\\": \\"sum\\"}"}}\n\n'
    b'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
    b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn",'
    b'"stop_sequence":null},"usage":{"output_tokens":15}}\n\n'
    b'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)


def _kind(handler: Callable[[httpx.Request], httpx.Response]) -> Kind:
    return Kind(transport=httpx.MockTransport(handler))


def _sse(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def test_a_recorded_stream_maps_to_neutral_events() -> None:
    """Rule (acceptance 9): the vendor's stream becomes text, usage and a stop - nothing of
    its own event names is left. Rule (contract v1.1): one `prompt` status first, once the
    API answered: it says nothing of its own stages."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _sse(STREAM)

    turn = Turn("model-a", "sys", (Message("user", "2+2"),), 100, SCHEMA)
    events = list(_kind(handler).open(PROFILE, ENV).turn(turn))
    assert events == [
        Status("prompt"),
        Usage(25, 0),
        TextDelta('{"n": 4, '),
        TextDelta('"why": "sum"}'),
        Usage(0, 15),
        Stop("end"),
    ]
    sent = json.loads(seen[0].content)
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert seen[0].headers["x-api-key"] == "sk-test-placeholder"


def test_the_sent_schema_is_compilable_and_looser() -> None:
    """Rule: bounds the compiler refuses are removed and objects closed; the gateway still
    validates against the full schema."""
    found = compilable(
        {**SCHEMA, "properties": {**SCHEMA["properties"], "k": {"oneOf": [{"type": "string"}]}}}
    )
    assert found["additionalProperties"] is False
    assert found["properties"]["n"] == {"type": "integer"}
    assert found["properties"]["why"] == {"type": "string"}
    assert "anyOf" in found["properties"]["k"] and "oneOf" not in found["properties"]["k"]


def test_a_plain_turn_has_no_output_config() -> None:
    """Control: no schema, no output_config."""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _sse(STREAM)

    list(_kind(handler).open(PROFILE, ENV).turn(Turn("model-a", "", (Message("user", "x"),), 10)))
    assert "output_config" not in seen[0] and "system" not in seen[0]


def test_refusal_and_stream_errors() -> None:
    """Rule: stop_reason refusal is a refusal; an `error` event is an upstream failure,
    retryable when the API says it is overloaded."""
    refusal = STREAM.replace(b'"end_turn"', b'"refusal"')
    backend = _kind(lambda r: _sse(refusal)).open(PROFILE, ENV)
    assert list(backend.turn(Turn("model-a", "", (Message("user", "x"),), 10)))[-1] == Stop(
        "refusal"
    )
    broken = (
        b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error",'
        b'"message":"Overloaded"}}\n\n'
    )
    backend = _kind(lambda r: _sse(broken)).open(PROFILE, ENV)
    with pytest.raises(UpstreamFailure, match="Overloaded") as caught:
        list(backend.turn(Turn("model-a", "", (Message("user", "x"),), 10)))
    assert caught.value.retryable


@pytest.mark.parametrize(
    ("options", "env", "said"),
    [
        ({}, ENV, "key_env"),
        ({"key_env": KEY_ENV}, {}, KEY_ENV),
        ({"key_env": KEY_ENV, "base_url_env": "NOPE_URL"}, ENV, "NOPE_URL"),
    ],
)
def test_a_missing_key_is_refused(options: dict[str, Any], env: dict[str, str], said: str) -> None:
    """Rule: no key, no backend; the refusal names the variable."""
    with pytest.raises(ConfigError, match=said):
        Kind().open(Profile("v", "anthropic", "m", options=options), env)


@pytest.fixture()
def gateway_url(tmp_path: Path) -> Iterator[Callable[[Kind], str]]:
    servers: list[GatewayServer] = []

    def start(kind: Kind) -> str:
        gateway = Gateway(
            {"vendor": PROFILE},
            {"anthropic": kind},
            [],
            Ledger(tmp_path / "u.jsonl"),
            "gw-key",
            active="vendor",
            environ=ENV,
        )
        server = GatewayServer(("127.0.0.1", 0), gateway)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("path", ["/v1/messages?beta=true", "/v1/messages/count_tokens"])
def test_an_exchange_is_byte_identical_apart_from_auth(
    path: str, gateway_url: Callable[[Kind], str]
) -> None:
    """Rule (acceptance 2): through the gateway, the request body and every header but the
    credential reach the API unchanged, and the API's answer reaches the client unchanged -
    streams with pings, count_tokens, and errors alike."""
    seen: list[httpx.Request] = []
    answers = {
        "/v1/messages": _sse(STREAM),
        "/v1/messages/count_tokens": httpx.Response(200, json={"input_tokens": 9}),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers[request.url.path]

    base = gateway_url(_kind(handler))
    raw = (
        b'{"model":"model-a","max_tokens":5,"stream":true,"thinking":{"type":"adaptive"},'
        b'"messages":[{"role":"user","content":"hi"}],"tools":[],"future_field":1}'
    )
    headers = {
        "authorization": "Bearer gw-key",
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "some-beta-2026-01-01,other-beta",
        "content-type": "application/json",
        "x-custom": "kept",
    }
    response = httpx.post(base + path, content=raw, headers=headers)
    upstream_answer = answers[path.split("?")[0]]
    assert response.status_code == 200 and response.content == upstream_answer.content
    sent = seen[0]
    assert sent.content == raw
    for name in ("anthropic-version", "anthropic-beta", "x-custom", "content-type"):
        assert sent.headers[name] == headers[name]
    assert sent.headers["x-api-key"] == "sk-test-placeholder"
    assert "authorization" not in sent.headers
    assert sent.url.query == (b"beta=true" if "beta" in path else b"")


def test_an_api_error_reaches_the_client_unchanged(gateway_url: Callable[[Kind], str]) -> None:
    """Rule: the client's retry logic matches the API's own error wording."""
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    base = gateway_url(_kind(lambda r: httpx.Response(529, json=error)))
    response = httpx.post(
        base + "/v1/messages",
        headers={"x-api-key": "gw-key"},
        json={"model": "model-a", "messages": []},
    )
    assert response.status_code == 529 and response.json() == error


LIVE_KEY = "ANTHROPIC_API_KEY"
LIVE_MODEL = os.environ.get("MODEL_GATEWAY_TEST_MESSAGES_MODEL", "")


@pytest.mark.integration
@pytest.mark.skipif(
    not (os.environ.get(LIVE_KEY) and LIVE_MODEL),
    reason=f"set {LIVE_KEY} and MODEL_GATEWAY_TEST_MESSAGES_MODEL to run",
)
def test_live_schema_task() -> None:
    """Opt-in (acceptance 8, vendor leg): a real schema task returns a validated object."""
    profile = Profile("live", "anthropic", LIVE_MODEL, options={"key_env": LIVE_KEY})
    with tempfile.TemporaryDirectory() as tmp:
        gateway = Gateway(
            {"live": profile},
            {"anthropic": Kind()},
            [],
            Ledger(Path(tmp) / "u.jsonl"),
            "k",
            environ=dict(os.environ),
        )
        request = service.parse_task(
            {
                "profile": "live",
                "instructions": "Add the numbers.",
                "input": {"a": 2, "b": 3},
                "schema": SCHEMA,
            }
        )
        status, body = service.collect(service.run(gateway, request))
    assert status == 200, body
    assert body["output"]["n"] == 5


MAP_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "object", "additionalProperties": {"type": "number"}}},
    "required": ["scores"],
}


def test_a_map_keeps_its_value_schema_and_is_not_forced() -> None:
    """Failure: every additionalProperties was dropped and replaced by false, so a map such as
    ``scores`` compiled to an object that only ``{}`` satisfies. Rule: a schema-valued or true
    additionalProperties is kept (compiled), false is added only where the original said
    nothing, and the result is never stricter than the original.

    Decision (the vendor's structured-outputs documentation, "JSON Schema limitations", read
    2026-12-08): additionalProperties must be false for every object, anything else is a 400,
    and an object with no listed keys can only be answered ``{}``. A map cannot be expressed,
    so a schema holding one is not forced: no output_config, the schema goes in the system
    prompt, and the gateway validates the answer against the full schema and retries."""
    found = compilable(
        {**MAP_SCHEMA, "properties": {**MAP_SCHEMA["properties"], "open": {"type": "object"}}}
    )
    assert found["additionalProperties"] is False
    assert found["properties"]["scores"] == {
        "type": "object",
        "additionalProperties": {"type": "number"},
    }
    assert found["properties"]["open"] == {"type": "object"}  # no keys listed: left open
    assert (
        compilable({"type": "object", "additionalProperties": True})["additionalProperties"] is True
    )
    nested = compilable(
        {"type": "object", "additionalProperties": {"type": "integer", "minimum": 1}}
    )
    assert nested["additionalProperties"] == {"type": "integer"}

    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _sse(STREAM)

    turn = Turn("model-a", "sys", (Message("user", "rate"),), 100, MAP_SCHEMA)
    list(_kind(handler).open(PROFILE, ENV).turn(turn))
    assert "output_config" not in seen[0]
    assert '"additionalProperties": {"type": "number"}' in seen[0]["system"]
    assert seen[0]["system"].startswith("sys\n\n")

    closed = Turn("model-a", "sys", (Message("user", "2+2"),), 100, SCHEMA)
    list(_kind(handler).open(PROFILE, ENV).turn(closed))
    assert seen[1]["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert seen[1]["system"] == "sys"


def test_a_map_typed_as_a_list_is_an_object_too() -> None:
    """Failure: ``"type": ["object", "null"]`` was not taken for an object, so a nullable map
    was forced natively and refused (400), and a nullable record was not closed. Rule: a type
    list holding ``object`` is an object for both compilable and forceable."""
    nullable_map = {"type": ["object", "null"], "additionalProperties": {"type": "number"}}
    assert not forceable(compilable(nullable_map))
    record = {"type": ["object", "null"], "properties": {"a": {"type": "string"}}}
    assert compilable(record)["additionalProperties"] is False
    assert not forceable({"type": ["null", "object"]})
    assert forceable(compilable(record))
