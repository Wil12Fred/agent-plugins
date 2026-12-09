"""The Ollama backend against a mock server; a live round trip only when one is configured."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from model_gateway import service
from model_gateway.gateway import Gateway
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
from model_gateway.usage import Ledger
from opscore.errors import ConfigError

from ollama_models.backend import Kind

PROFILE = Profile("local", "ollama", "small-model", options={"base_url_env": "OLLAMA_TEST_URL"})
ENV = {"OLLAMA_TEST_URL": "http://ollama.test:11434"}
SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}

# A recorded /api/chat stream, shape as Ollama documents it.
CHAT_STREAM = [
    {"model": "small-model", "message": {"role": "assistant", "content": '{"n"'}, "done": False},
    {"model": "small-model", "message": {"role": "assistant", "content": ": 4}"}, "done": False},
    {
        "model": "small-model",
        "message": {"role": "assistant", "content": ""},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 21,
        "eval_count": 6,
    },
]


def _ndjson(chunks: list[dict[str, Any]]) -> bytes:
    return b"".join(json.dumps(c).encode() + b"\n" for c in chunks)


RESIDENT = {"models": [{"name": "small-model:latest", "model": "small-model:latest"}]}


def _kind(handler: Callable[[httpx.Request], httpx.Response], ps: Any = RESIDENT) -> Kind:
    """``handler`` answers everything but ``/api/ps``, which lists ``ps`` (the model is
    resident by default); ``ps=None`` hands ``/api/ps`` to ``handler`` as well."""

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps" and ps is not None:
            return httpx.Response(200, json=ps)
        return handler(request)

    return Kind(transport=httpx.MockTransport(route))


def _turn(schema: Any = None) -> Turn:
    return Turn("small-model", "be brief", (Message("user", "2+2"),), 64, schema)


def test_a_schema_goes_into_format() -> None:
    """Rule: Ollama forces a schema natively, through /api/chat `format`."""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=_ndjson(CHAT_STREAM))

    events = list(_kind(handler).open(PROFILE, ENV).turn(_turn(SCHEMA)))
    assert seen[0]["format"] == SCHEMA and seen[0]["messages"][0]["role"] == "system"
    assert seen[0]["options"] == {"num_predict": 64}
    assert events == [
        Status("generating", {"tokens": 1}),
        TextDelta('{"n"'),
        TextDelta(": 4}"),
        Usage(21, 6),
        Stop("end"),
    ]


def test_no_schema_sends_no_format() -> None:
    """Control: a plain turn carries no `format`."""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=_ndjson(CHAT_STREAM))

    list(_kind(handler).open(PROFILE, ENV).turn(_turn()))
    assert "format" not in seen[0]


def test_length_is_max_tokens() -> None:
    """Rule: done_reason length maps to stop_reason max_tokens."""
    stream = [{**CHAT_STREAM[-1], "done_reason": "length"}]
    backend = _kind(lambda r: httpx.Response(200, content=_ndjson(stream))).open(PROFILE, ENV)
    assert list(backend.turn(_turn()))[-1] == Stop("max_tokens")


def test_a_refused_connection_is_unreachable() -> None:
    """Rule: a server that does not answer is Unreachable (503 retryable in the contract)."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(Unreachable):
        next(_kind(handler, ps=None).open(PROFILE, ENV).turn(_turn()))


def test_an_error_status_is_upstream_with_its_reason() -> None:
    """Rule: the server's own reason is kept in the failure."""
    backend = _kind(
        lambda r: httpx.Response(404, json={"error": "model 'x' not found"}), ps=None
    ).open(PROFILE, ENV)
    with pytest.raises(UpstreamFailure, match="not found") as caught:
        next(backend.turn(_turn()))
    assert caught.value.status == 404 and not caught.value.retryable


def test_messages_pass_through_unchanged() -> None:
    """Rule (acceptance 3): the coding agent's format goes to Ollama's /v1/messages as bytes,
    headers kept, no translator."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, content=b"event: ping\ndata: {}\n\n", headers={"content-type": "text/event-stream"}
        )

    raw = b'{"model":"small-model","stream":true,"messages":[]}'
    reply = (
        _kind(handler)
        .open(PROFILE, ENV)
        .send(Exchange("messages", "generate", raw, {"version-header": "1"}, True, "beta=true"))
    )
    assert reply.read() == b"event: ping\ndata: {}\n\n"
    assert str(seen[0].url) == "http://ollama.test:11434/v1/messages?beta=true"
    assert seen[0].content == raw and seen[0].headers["version-header"] == "1"


@pytest.mark.parametrize(
    ("options", "env", "said"),
    [
        ({}, ENV, "base_url_env"),
        ({"base_url_env": "OLLAMA_TEST_URL"}, {}, "OLLAMA_TEST_URL"),
        ({"base_url_env": "OLLAMA_TEST_URL", "key_env": "X"}, ENV, "unknown"),
    ],
)
def test_a_missing_address_is_refused(
    options: dict[str, Any], env: dict[str, str], said: str
) -> None:
    """Rule: no default address; the refusal names the key or variable."""
    profile = Profile("local", "ollama", "m", options=options)
    with pytest.raises(ConfigError, match=said):
        Kind().open(profile, env)


def test_a_schema_task_through_the_gateway() -> None:
    """Rule (acceptance 8, Ollama leg): a schema task returns a validated object."""
    import tempfile
    from pathlib import Path

    backend_kind = _kind(lambda r: httpx.Response(200, content=_ndjson(CHAT_STREAM)))
    with tempfile.TemporaryDirectory() as tmp:
        gateway = Gateway(
            {"local": PROFILE},
            {"ollama": backend_kind},
            [],
            Ledger(Path(tmp) / "u.jsonl"),
            "k",
            environ=ENV,
        )
        request = service.parse_task(
            {"profile": "local", "instructions": "add", "input": "2+2", "schema": SCHEMA}
        )
        status, body = service.collect(service.run(gateway, request))
    assert status == 200 and body["output"] == {"n": 4}


LIVE_URL = os.environ.get("MODEL_GATEWAY_TEST_OLLAMA_URL", "")
LIVE_MODEL = os.environ.get("MODEL_GATEWAY_TEST_OLLAMA_MODEL", "")


@pytest.mark.integration
@pytest.mark.skipif(
    not (LIVE_URL and LIVE_MODEL),
    reason="set MODEL_GATEWAY_TEST_OLLAMA_URL and MODEL_GATEWAY_TEST_OLLAMA_MODEL to run",
)
def test_live_schema_task() -> None:
    """Opt-in: a real Ollama returns an object that validates (acceptance 8)."""
    import tempfile
    from pathlib import Path

    from ollama_models.backend import KIND

    profile = Profile(
        "live", "ollama", LIVE_MODEL, options={"base_url_env": "MODEL_GATEWAY_TEST_OLLAMA_URL"}
    )
    with tempfile.TemporaryDirectory() as tmp:
        gateway = Gateway(
            {"live": profile},
            {"ollama": KIND},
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
    assert isinstance(body["output"]["n"], int)


def test_the_context_window_is_the_resident_model_s_context_length() -> None:
    """Rule (gateway contract v1.2): the window is ``/api/ps``'s ``context_length`` for the
    model (the size it was loaded with), kept once seen; unknown before it has been seen."""
    listed: list[Any] = [{"models": []}]

    def route(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ps"
        return httpx.Response(200, json=listed[0])

    backend = Kind(transport=httpx.MockTransport(route)).open(PROFILE, ENV)
    assert backend.context_window("small-model") is None
    listed[0] = {
        "models": [
            {"name": "other:latest", "model": "other:latest", "context_length": 8192},
            {"name": "small-model:latest", "model": "small-model:latest", "context_length": 131072},
        ]
    }
    assert backend.context_window("small-model") == 131072
    listed[0] = {"models": []}  # unloaded since: the size it ran with is still the answer
    assert backend.context_window("small-model") == 131072
    assert backend.context_window("other") is None


def test_a_server_without_context_length_says_no_window() -> None:
    """Control: an older server (no ``context_length``) or one that fails gives ``None``."""
    backend = _kind(lambda r: httpx.Response(500)).open(PROFILE, ENV)
    assert backend.context_window("small-model") is None
    broken = _kind(lambda r: httpx.Response(500), ps=None).open(PROFILE, ENV)
    assert broken.context_window("small-model") is None
