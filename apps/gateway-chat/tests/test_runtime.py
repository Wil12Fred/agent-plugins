"""The gateway-chat engine against a fake gateway replaying the contract's fixtures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from conftest import KEY, SCHEMA, FakeGateway, streamed
from opscore.errors import ConfigError

from gateway_chat.client import Gateway
from gateway_chat.runtime import RUNTIME, GatewayChatRuntime
from gateway_chat.spec import ChatSpec, parse


@dataclass(frozen=True)
class Exchange:
    key: str
    text: str
    schema: dict[str, Any]
    schema_file: Path
    context: Any = None
    history: Any = None


def spec_for(tmp_path: Path, url: str) -> ChatSpec:
    instructions = tmp_path / "instructions.md"
    instructions.write_text("You are a patient tutor.", encoding="utf-8")
    found, _ = parse(
        {
            "session": "tutor-u1",
            "cwd": str(tmp_path),
            "gateway_url": url,
            "gateway_key_env": "TEST_GATEWAY_KEY",
            "gateway_profile": "local",
            "instructions_file": str(instructions),
        },
        "profile 'tutor'",
    )
    return found


def runtime() -> GatewayChatRuntime:
    return GatewayChatRuntime(connect=lambda spec: Gateway(spec.gateway_url, KEY))


def turn(
    engine: GatewayChatRuntime,
    spec: ChatSpec,
    text: str = "Is 'I has a cat' correct?",
    record: dict[str, Any] | None = None,
    context: Any = None,
    history: Any = None,
) -> tuple[Any, list[tuple[str, Any]]]:
    events: list[tuple[str, Any]] = []
    exchange = Exchange("u1", text, SCHEMA, spec.instructions_file, context, history)
    answer = engine.converse(spec, record or {}, exchange, lambda n, d: events.append((n, d)))
    return answer, events


def test_a_schema_turn_relays_the_gateway(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: one message is one /v1/chat with the instructions as system, the schema and
    ``stream``; json.delta and usage are relayed unchanged, start carries the session; the
    answer is the gateway's done.output."""
    gateway.script("/v1/chat", streamed("schema-chat-turn"))
    spec = spec_for(tmp_path, gateway.url)
    answer, events = turn(runtime(), spec)
    [body] = gateway.bodies("/v1/chat")
    assert body["system"] == "You are a patient tutor."
    assert body["schema"] == SCHEMA and body["stream"] is True and body["profile"] == "local"
    assert body["messages"] == [{"role": "user", "content": "Is 'I has a cat' correct?"}]
    assert gateway.requests[0][2] == f"Bearer {KEY}"
    names = [n for n, _ in events]
    assert names == ["start", "json.delta", "json.delta", "usage"]
    assert events[0][1]["resumed"] is False and events[0][1]["model"] == "fake-model"
    assert events[2][1] == {"partial": {"verdict": "incorrect", "explanation": "Use have with I."}}
    # A v1 gateway's usage gains context_tokens: the whole window went, so input + output.
    usage = events[3][1]
    assert usage["context_tokens"] == usage["input_tokens"] + usage["output_tokens"]
    assert answer.error == "" and answer.output == {
        "verdict": "incorrect",
        "explanation": "Use have with I.",
    }
    sid = answer.session_id
    assert answer.record == {"conversation_id": sid, "transcripts": [sid]}
    assert "metadata" not in body  # who writes is not the model's business


def test_status_events_are_relayed_unchanged(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule (contract v1.1): the gateway's `status` events reach the caller as they came,
    after `start`, in order."""
    status, kind, body = streamed("schema-chat-turn")
    stages = [
        {"stage": "loading", "elapsed_ms": 1002, "detail": {"model": "m", "load_estimate_ms": 9}},
        {"stage": "prompt", "elapsed_ms": 2004, "detail": {"model": "m", "messages": 1}},
        {"stage": "generating", "elapsed_ms": 3000, "detail": {"model": "m", "tokens": 1}},
    ]
    said = "".join(f"event: status\ndata: {json.dumps(s)}\n\n" for s in stages).encode()
    start, rest = body.split(b"\n\n", 1)
    gateway.script("/v1/chat", (status, kind, start + b"\n\n" + said + rest))
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url))
    assert [n for n, _ in events] == [
        "start",
        "status",
        "status",
        "status",
        "json.delta",
        "json.delta",
        "usage",
    ]
    assert [d for n, d in events if n == "status"] == stages
    assert answer.error == ""


SAID = [{"role": "user", "content": "hola"}, {"role": "assistant", "content": "buenas"}]


def test_a_conversation_goes_on_with_what_the_application_sends(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    """Rule: the application's history goes before the new message, as it was sent; the context
    goes with this message only. Nothing is written: it used to keep a copy of what the
    application had already stored, and dropped its oldest part."""
    gateway.script("/v1/chat", streamed("schema-chat-turn"), streamed("schema-chat-turn"))
    spec = spec_for(tmp_path, gateway.url)
    before = sorted(tmp_path.rglob("*"))
    first, _ = turn(runtime(), spec)
    second, events = turn(
        runtime(), spec, "And 'she go'?", first.record, {"lesson": "l-3"}, tuple(SAID)
    )
    assert events[0][1]["resumed"] is True and second.session_id == first.session_id
    sent = gateway.bodies("/v1/chat")[1]["messages"]
    assert sent[:2] == SAID and len(sent) == 3
    assert (
        sent[2]["content"].startswith("And 'she go'?") and '"lesson": "l-3"' in sent[2]["content"]
    )
    assert sorted(tmp_path.rglob("*")) == before


def test_a_conversation_that_goes_on_without_its_history_is_refused(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    """Rule: the model would answer as if nothing had been said, and nobody would notice."""
    gateway.script("/v1/chat", *[streamed("schema-chat-turn")] * 2)
    spec = spec_for(tmp_path, gateway.url)
    first, _ = turn(runtime(), spec)  # control: a first message needs none
    answer, _ = turn(runtime(), spec, "And?", first.record)
    assert answer.error == "invalid_request" and "history" in answer.message
    assert len(gateway.bodies("/v1/chat")) == 1
    assert turn(runtime(), spec, "And?", first.record, history=())[0].error == ""  # said: nothing


@pytest.mark.parametrize(
    ("fixture_name", "code", "retryable"),
    [("schema-mismatch", "schema_mismatch", True), ("refusal", "refusal", False)],
)
def test_a_gateway_error_event_is_the_answer_and_begins_no_conversation(
    tmp_path: Path, gateway: FakeGateway, fixture_name: str, code: str, retryable: bool
) -> None:
    """Rule: an ``error`` event ends the turn with its code; ``start`` was still sent first,
    and the next message is still the first of its conversation."""
    gateway.script("/v1/chat", streamed(fixture_name))
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url))
    assert (answer.error, answer.retryable) == (code, retryable)
    assert events[0][0] == "start" and "done" not in [n for n, _ in events]
    assert answer.record is None


def test_unreachable_before_a_stream_is_retryable(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: the contract's error body before a stream (503 unreachable) is the answer."""
    gateway.script("/v1/chat", streamed("unreachable"))
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url))
    assert (answer.error, answer.retryable) == ("unreachable", True)
    assert events == []


def test_no_gateway_at_all_is_unreachable(tmp_path: Path) -> None:
    """Rule: a refused connection is ``unreachable``, not a traceback."""
    answer, _ = turn(runtime(), spec_for(tmp_path, "http://127.0.0.1:9"))
    assert answer.error == "unreachable" and answer.retryable


def test_the_key_is_read_at_each_turn_and_refused_when_unset(tmp_path: Path) -> None:
    """Rule: no key, no call: the refusal names the variable. Control: set, it connects."""
    spec = spec_for(tmp_path, "http://127.0.0.1:9")
    with pytest.raises(ConfigError, match="TEST_GATEWAY_KEY"):
        RUNTIME.connect(spec)
    from gateway_chat.runtime import gateway_of

    assert gateway_of(spec, {"TEST_GATEWAY_KEY": "k"}).url == "http://127.0.0.1:9"
    answer, _ = turn(GatewayChatRuntime(), spec)
    assert answer.error == "upstream" and "TEST_GATEWAY_KEY" in answer.message


def test_nothing_has_a_default(tmp_path: Path) -> None:
    """Rule: every gateway key is required; a key's value where its variable's name belongs
    is refused. Control: the complete set parses."""
    instructions = tmp_path / "i.md"
    instructions.write_text("x", encoding="utf-8")
    full = {
        "session": "s",
        "cwd": str(tmp_path),
        "gateway_url": "http://127.0.0.1:8080/",
        "gateway_key_env": "K",
        "gateway_profile": "p",
        "instructions_file": str(instructions),
    }
    assert parse(full, "w")[0].gateway_url == "http://127.0.0.1:8080"
    for key in ("gateway_url", "gateway_key_env", "gateway_profile", "instructions_file"):
        with pytest.raises(ConfigError, match=key):
            parse({k: v for k, v in full.items() if k != key}, "w")
    with pytest.raises(ConfigError, match="gateway_key_env"):
        parse({**full, "gateway_key_env": "sk-not a variable"}, "w")
    with pytest.raises(ConfigError, match="gateway_url"):
        parse({**full, "gateway_url": "127.0.0.1:8080"}, "w")


def test_it_answers_keyed_sessions_only(tmp_path: Path) -> None:
    """Rule: a route's prompt is refused with advice; nothing to start or restart."""
    spec = spec_for(tmp_path, "http://127.0.0.1:9")
    assert RUNTIME.deliver(spec, {}, "x", recent=False).action == "error"
    assert RUNTIME.ensure(spec, {}, recent=False).action == "idle"
    assert not RUNTIME.restartable(spec)
    assert RUNTIME.owns({"conversation_id": "c"}, "c") and not RUNTIME.owns({}, "c")
    assert json.loads(json.dumps(RUNTIME.summary(spec)))["gateway_profile"] == "local"


def test_a_key_switches_to_an_earlier_conversation_of_its_own_only(tmp_path: Path) -> None:
    """Rule: only the ids are known here. Control: one the key never had is refused. A record
    from when the conversations were kept here names only its current one."""
    spec = spec_for(tmp_path, "http://127.0.0.1:9")
    record = {"conversation_id": "c2", "transcripts": ["c1", "c2"]}
    back = RUNTIME.switch(spec, record, "c1")
    assert back == {"conversation_id": "c1", "transcripts": ["c1", "c2"]}
    assert RUNTIME.switch(spec, record, "") == {**back, "conversation_id": ""}
    assert RUNTIME.switch(spec, record, "someone-elses") is None
    assert RUNTIME.switch(spec, {"conversation_id": "c9"}, "c9") is not None


# --- models ------------------------------------------------------------------
def health(*profiles: dict[str, Any]) -> tuple[int, str, bytes]:
    body = {"ok": True, "version": "1", "profiles": list(profiles)}
    return 200, "application/json", json.dumps(body).encode("utf-8")


def test_models_are_the_gateways_profiles(
    gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_GATEWAY_KEY", KEY)
    gateway.script(
        "/v1/health",
        health(
            {
                "name": "local",
                "backend": "b",
                "model": "m1",
                "structured": True,
                "context_window": 131072,
            },
            {"name": "plain", "backend": "b", "model": "m2", "structured": False},
        ),
    )
    keys = {"gateway_url": gateway.url, "gateway_key_env": "TEST_GATEWAY_KEY"}
    rows = RUNTIME.models(keys)
    assert rows == [
        {
            "id": "local",
            "label": "local (m1)",
            "available": True,
            "reason": "",
            "context_window": 131072,
        },
        {
            "id": "plain",
            "label": "plain (m2)",
            "available": False,
            "reason": "its backend cannot force a schema",
            "context_window": None,
        },
    ]
    assert gateway.requests[0][2] == f"Bearer {KEY}"
    assert RUNTIME.model_key == "gateway_profile"


def test_models_say_why_the_gateway_cannot_be_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError, match="no gateway to ask"):
        RUNTIME.models({})
    keys = {"gateway_url": "http://127.0.0.1:9", "gateway_key_env": "TEST_GATEWAY_KEY"}
    with pytest.raises(ConfigError, match="TEST_GATEWAY_KEY is not set"):
        RUNTIME.models(keys)
    monkeypatch.setenv("TEST_GATEWAY_KEY", KEY)
    with pytest.raises(RuntimeError, match="gateway unreachable"):
        RUNTIME.models(keys)


def test_a_gateway_s_own_context_tokens_are_kept(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: a v1.2 gateway's ``context_tokens`` and ``context_window`` pass unchanged."""
    status, kind, body = streamed("schema-chat-turn")
    said = b'"cost_estimate":0.0}'
    assert said in body
    body = body.replace(said, b'"cost_estimate":0.0,"context_tokens":7,"context_window":99}')
    gateway.script("/v1/chat", (status, kind, body))
    _, events = turn(runtime(), spec_for(tmp_path, gateway.url))
    usage = dict(events)["usage"]
    assert usage["context_tokens"] == 7 and usage["context_window"] == 99


def test_no_counts_is_unknown_not_zero() -> None:
    """Failure it prevents: a v1.2 gateway whose backend reported no counts sends 0/0
    without context_tokens; the old-gateway fallback turned that into "0 in context"."""
    from gateway_chat.runtime import with_context

    usage = {"input_tokens": 0, "output_tokens": 0}
    assert "context_tokens" not in with_context(usage)
    assert with_context({"input_tokens": 5, "output_tokens": 2})["context_tokens"] == 7
