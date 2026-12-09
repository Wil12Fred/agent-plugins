"""The gateway-chat engine against a fake gateway replaying the contract's fixtures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from conftest import KEY, SCHEMA, FakeGateway, streamed, task_answer
from opscore.errors import ConfigError

from gateway_chat import history
from gateway_chat.client import Gateway
from gateway_chat.runtime import RUNTIME, GatewayChatRuntime
from gateway_chat.spec import ChatSpec, parse


@dataclass(frozen=True)
class Exchange:
    key: str
    text: str
    schema: dict[str, Any]
    schema_file: Path
    home: Path
    context: Any = None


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
    home: Path,
    text: str = "Is 'I has a cat' correct?",
    record: dict[str, Any] | None = None,
    context: Any = None,
) -> tuple[Any, list[tuple[str, Any]]]:
    events: list[tuple[str, Any]] = []
    exchange = Exchange("u1", text, SCHEMA, home / "s.json", home, context)
    answer = engine.converse(spec, record or {}, exchange, lambda n, d: events.append((n, d)))
    return answer, events


def test_a_schema_turn_relays_the_gateway_and_keeps_the_history(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    """Rule: one message is one /v1/chat with the instructions as system, the schema and
    ``stream``; json.delta and usage are relayed unchanged, start carries the session; the
    answer is the gateway's done.output, and the turn is stored."""
    gateway.script("/v1/chat", streamed("schema-chat-turn"))
    spec = spec_for(tmp_path, gateway.url)
    home = tmp_path / "u1"
    answer, events = turn(runtime(), spec, home)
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
    assert answer.record == {"conversation_id": answer.session_id}
    kept = history.load(home, answer.session_id)
    assert kept.conversation_id == answer.session_id
    assert [m["role"] for m in kept.messages] == ["user", "assistant"]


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
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url), tmp_path / "u1")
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


def test_the_next_turn_resumes_with_the_history(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: a second message sends the first exchange back, says ``resumed``, keeps the same
    conversation id; the application's context reaches this message only."""
    gateway.script("/v1/chat", streamed("schema-chat-turn"), streamed("schema-chat-turn"))
    spec = spec_for(tmp_path, gateway.url)
    home = tmp_path / "u1"
    first, _ = turn(runtime(), spec, home)
    second, events = turn(
        runtime(), spec, home, "And 'she go'?", first.record, context={"lesson": "l-3"}
    )
    assert events[0] == ("start", {**events[0][1], "resumed": True})
    assert second.session_id == first.session_id
    sent = gateway.bodies("/v1/chat")[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert (
        sent[-1]["content"].startswith("And 'she go'?") and '"lesson": "l-3"' in sent[-1]["content"]
    )
    assert history.load(home, first.session_id).messages[-2]["content"] == "And 'she go'?"


@pytest.mark.parametrize(
    ("fixture_name", "code", "retryable"),
    [("schema-mismatch", "schema_mismatch", True), ("refusal", "refusal", False)],
)
def test_a_gateway_error_event_is_the_answer_and_nothing_is_stored(
    tmp_path: Path, gateway: FakeGateway, fixture_name: str, code: str, retryable: bool
) -> None:
    """Rule: an ``error`` event ends the turn with its code; ``start`` was still sent first,
    and the history does not keep a message that got no answer."""
    gateway.script("/v1/chat", streamed(fixture_name))
    home = tmp_path / "u1"
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url), home)
    assert (answer.error, answer.retryable) == (code, retryable)
    assert events[0][0] == "start" and "done" not in [n for n, _ in events]
    assert history.ids(home) == []


def test_unreachable_before_a_stream_is_retryable(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: the contract's error body before a stream (503 unreachable) is the answer."""
    gateway.script("/v1/chat", streamed("unreachable"))
    answer, events = turn(runtime(), spec_for(tmp_path, gateway.url), tmp_path / "u1")
    assert (answer.error, answer.retryable) == ("unreachable", True)
    assert events == []


def test_no_gateway_at_all_is_unreachable(tmp_path: Path) -> None:
    """Rule: a refused connection is ``unreachable``, not a traceback."""
    answer, _ = turn(runtime(), spec_for(tmp_path, "http://127.0.0.1:9"), tmp_path / "u1")
    assert answer.error == "unreachable" and answer.retryable


def test_a_long_conversation_is_folded_into_a_summary(tmp_path: Path, gateway: FakeGateway) -> None:
    """Rule: past 40 messages, the older ones go into the summary (one /v1/tasks), the window
    starts with a user message, and the summary reaches the next turn's system."""
    home = tmp_path / "u1"
    kept = history.new()
    for n in range(20):
        kept = kept.with_turn(f"q{n}", f"a{n}")
    history.save(home, kept)
    gateway.script("/v1/chat", streamed("schema-chat-turn"), streamed("schema-chat-turn"))
    gateway.script("/v1/tasks", task_answer({"summary": "They asked twenty questions."}))
    spec = spec_for(tmp_path, gateway.url)
    turn(runtime(), spec, home, record={"conversation_id": kept.conversation_id})
    sent = gateway.bodies("/v1/chat")[0]["messages"]
    assert len(sent) == 41 and sent[0]["role"] == "user"
    folded = history.load(home, kept.conversation_id)
    assert len(folded.messages) == history.WINDOW
    assert folded.summary == "They asked twenty questions."
    assert gateway.bodies("/v1/tasks")[0]["input"]["messages"][0]["content"] == "q0"
    turn(runtime(), spec, home, record={"conversation_id": kept.conversation_id})
    assert "They asked twenty questions." in gateway.bodies("/v1/chat")[1]["system"]


def test_a_failed_summary_keeps_the_messages_for_later(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    """Rule: a summary that fails loses nothing: the messages stay and the window is still
    bounded. Control for the fold above."""
    home = tmp_path / "u1"
    kept = history.new()
    for n in range(20):
        kept = kept.with_turn(f"q{n}", f"a{n}")
    history.save(home, kept)
    gateway.script("/v1/chat", streamed("schema-chat-turn"))
    gateway.script("/v1/tasks", streamed("unreachable"))
    record = {"conversation_id": kept.conversation_id}
    turn(runtime(), spec_for(tmp_path, gateway.url), home, record=record)
    found = history.load(home, kept.conversation_id)
    assert len(found.messages) == 42 and found.summary == ""
    assert len(found.window()) == history.WINDOW


def test_storage_is_bounded_when_summaries_keep_failing() -> None:
    """Rule: past KEEP messages the oldest are dropped and counted; the system says so."""
    kept = history.new()
    for n in range(history.KEEP):
        kept = kept.with_turn(f"q{n}", f"a{n}")
    bounded = kept.bounded()
    assert len(bounded.messages) == history.KEEP and bounded.dropped == history.KEEP
    assert "could not be summarised" in bounded.system("I.")
    assert history.new().bounded().dropped == 0


def test_the_key_is_read_at_each_turn_and_refused_when_unset(tmp_path: Path) -> None:
    """Rule: no key, no call: the refusal names the variable. Control: set, it connects."""
    spec = spec_for(tmp_path, "http://127.0.0.1:9")
    with pytest.raises(ConfigError, match="TEST_GATEWAY_KEY"):
        RUNTIME.connect(spec)
    from gateway_chat.runtime import gateway_of

    assert gateway_of(spec, {"TEST_GATEWAY_KEY": "k"}).url == "http://127.0.0.1:9"
    answer, _ = turn(GatewayChatRuntime(), spec, tmp_path / "u1")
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


def test_a_key_keeps_several_conversations_and_switches_between_them(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    """Rule: each conversation is stored under its id; ``switch`` makes an earlier one current
    and the next turn sends its history, the other kept. Control: an id the key does not
    have is refused, and so is one that could be a path."""
    gateway.script("/v1/chat", *[streamed("schema-chat-turn")] * 3)
    spec = spec_for(tmp_path, gateway.url)
    home = tmp_path / "u1"
    first, _ = turn(runtime(), spec, home, "first conversation")
    second, _ = turn(runtime(), spec, home, "second conversation")  # no record: a new one
    assert first.session_id != second.session_id
    assert sorted(history.ids(home)) == sorted([first.session_id, second.session_id])
    record = RUNTIME.switch(spec, dict(second.record), first.session_id, home)
    assert record == {"conversation_id": first.session_id}
    third, events = turn(runtime(), spec, home, "back to the first", record)
    assert third.session_id == first.session_id and events[0][1]["resumed"] is True
    sent = gateway.bodies("/v1/chat")[2]["messages"]
    assert sent[0]["content"] == "first conversation"
    assert len(history.load(home, second.session_id).messages) == 2
    assert RUNTIME.switch(spec, {}, "conv_unknown", home) is None
    assert RUNTIME.switch(spec, {}, "../u2", home) is None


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
    _, events = turn(runtime(), spec_for(tmp_path, gateway.url), tmp_path / "u1")
    usage = dict(events)["usage"]
    assert usage["context_tokens"] == 7 and usage["context_window"] == 99


def test_no_counts_is_unknown_not_zero() -> None:
    """Failure it prevents: a v1.2 gateway whose backend reported no counts sends 0/0
    without context_tokens; the old-gateway fallback turned that into "0 in context"."""
    from gateway_chat.runtime import with_context

    usage = {"input_tokens": 0, "output_tokens": 0}
    assert "context_tokens" not in with_context(usage)
    assert with_context({"input_tokens": 5, "output_tokens": 2})["context_tokens"] == 7
