"""Contract v1 in process: request checks, the event order, retries, refusals, budgets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeBackend, make_gateway

from model_gateway import service
from model_gateway.errors import GatewayError
from model_gateway.ports import Budget, Prices, Profile

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "integer"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def chat(**extra: Any) -> dict[str, Any]:
    return {"profile": "local", "messages": [{"role": "user", "content": "hi"}], **extra}


def task(**extra: Any) -> dict[str, Any]:
    return {"profile": "local", "instructions": "add", "input": {"a": 1}, "schema": SCHEMA, **extra}


def events(tmp_path: Path, backend: FakeBackend, request: service.Request) -> list[Any]:
    return list(service.run(make_gateway(tmp_path, backend), request))


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"messages": [{"role": "user", "content": "x"}]},
        chat(messages=[]),
        chat(messages=[{"role": "assistant", "content": "x"}]),
        chat(messages=[{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]),
        chat(messages=[{"role": "user", "content": [{"type": "text"}]}]),
        chat(messages=[{"role": "user", "content": "x"}] * 65),
        chat(stream="yes"),
        chat(tools=[]),
        chat(max_tokens=0),
    ],
)
def test_a_body_outside_the_contract_is_invalid_request(body: Any) -> None:
    """Rule: messages alternate, start and end with user, at most 64, text only; no
    unknown fields."""
    with pytest.raises(GatewayError) as caught:
        service.parse_chat(body)
    assert caught.value.code == "invalid_request" and caught.value.status == 400


def test_a_contract_body_parses() -> None:
    """Control: the contract's own example is accepted."""
    found = service.parse_chat(
        chat(
            system="s",
            max_tokens=10,
            stream=True,
            schema=SCHEMA,
            metadata={"app": "a", "conversation_id": "c"},
        )
    )
    assert found.stream and found.max_tokens == 10


def test_a_task_needs_a_schema_and_bounded_retries() -> None:
    """Rule: `schema` is required; `max_retries` is 0-2."""
    with pytest.raises(GatewayError, match="schema"):
        service.parse_task({k: v for k, v in task().items() if k != "schema"})
    with pytest.raises(GatewayError, match="max_retries"):
        service.parse_task(task(max_retries=3))
    assert service.parse_task(task(max_retries=0)).retries == 0


def test_a_bad_schema_is_invalid_schema() -> None:
    """Rule: an unusable schema is 422 invalid_schema, before any backend is asked."""
    with pytest.raises(GatewayError) as caught:
        service.parse_task(task(schema={"type": "object", "if": {}, "oops": 1}))
    assert caught.value.code == "invalid_schema" and caught.value.status == 422


def test_a_chat_turn_streams_in_contract_order(tmp_path: Path) -> None:
    """Rule: start, text.delta..., usage, done - and done carries the whole text."""
    backend = FakeBackend([[{"text": "Hel"}, {"text": "lo"}, {"usage": [5, 2]}, {"stop": "end"}]])
    found = events(tmp_path, backend, service.parse_chat(chat()))
    assert [n for n, _ in found] == ["start", "text.delta", "text.delta", "usage", "done"]
    assert found[0][1]["version"] == "1" and found[0][1]["id"].startswith("gw_")
    assert found[-1][1] == {"output": None, "text": "Hello", "stop_reason": "end"}
    assert found[-2][1] == {
        "input_tokens": 5,
        "output_tokens": 2,
        "cost_estimate": 0.0,
        "context_tokens": 7,
    }


def test_a_schema_answer_is_validated_and_streams_json_deltas(tmp_path: Path) -> None:
    """Rule: a schema turn sends json.delta (not text.delta) and done carries the object."""
    backend = FakeBackend([[{"text": '{"answer"'}, {"text": ": 2}"}, {"stop": "end"}]])
    found = events(tmp_path, backend, service.parse_task(task()))
    names = [n for n, _ in found]
    assert "text.delta" not in names and "json.delta" in names
    assert found[-1] == (
        "done",
        {"output": {"answer": 2}, "text": '{"answer": 2}', "stop_reason": "end"},
    )
    assert backend.turns[0].schema == SCHEMA


def test_a_mismatch_is_retried_with_the_errors(tmp_path: Path) -> None:
    """Rule: one retry with the validation errors appended, then the valid answer wins."""
    backend = FakeBackend([[{"text": '{"answer": "two"}'}], [{"text": '{"answer": 2}'}]])
    found = events(tmp_path, backend, service.parse_task(task()))
    assert found[-1][1]["output"] == {"answer": 2}
    retry = backend.turns[1].messages
    assert retry[-2].role == "assistant" and "$.answer" in retry[-1].content


def test_schema_mismatch_after_the_retries(tmp_path: Path) -> None:
    """Rule: after max_retries the answer is `schema_mismatch`, retryable."""
    backend = FakeBackend([[{"text": "{}"}], [{"text": "{}"}], [{"text": "{}"}]])
    found = events(tmp_path, backend, service.parse_task(task(max_retries=2)))
    assert len(backend.turns) == 3
    name, data = found[-1]
    assert name == "error" and data["code"] == "schema_mismatch" and data["retryable"] is True


def test_no_retry_when_max_retries_is_zero(tmp_path: Path) -> None:
    """Control: max_retries 0 asks once."""
    backend = FakeBackend([[{"text": "{}"}]])
    events(tmp_path, backend, service.parse_task(task(max_retries=0)))
    assert len(backend.turns) == 1


def test_a_refusal_is_an_error_event_and_a_200_body(tmp_path: Path) -> None:
    """Rule: refusal is an `error` event when streaming, a 200 with stop_reason refusal not."""
    backend = FakeBackend([[{"text": "I can't."}, {"stop": "refusal"}]] * 2)
    found = events(tmp_path, backend, service.parse_chat(chat()))
    assert found[-1][0] == "error" and found[-1][1]["code"] == "refusal"
    status, body = service.collect(
        service.run(make_gateway(tmp_path, backend), service.parse_chat(chat()))
    )
    assert status == 200 and body["stop_reason"] == "refusal" and body["output"] is None


def test_unreachable_fails_before_the_stream(tmp_path: Path) -> None:
    """Rule: a backend that does not answer is a 503 HTTP error, not a started stream."""
    backend = FakeBackend([[{"unreachable": "connection refused"}]])
    with pytest.raises(GatewayError) as caught:
        service.run(make_gateway(tmp_path, backend), service.parse_chat(chat()))
    assert caught.value.status == 503 and caught.value.retryable
    row = json.loads((tmp_path / "usage.jsonl").read_text())
    assert row["status"] == "unreachable"


def test_a_structureless_backend_refuses_a_schema(tmp_path: Path) -> None:
    """Rule: structured: false refuses a schema with invalid_request; never prompt-and-hope."""
    backend = FakeBackend([], structured=False)
    with pytest.raises(GatewayError) as caught:
        service.run(make_gateway(tmp_path, backend), service.parse_chat(chat(schema=SCHEMA)))
    assert caught.value.code == "invalid_request"
    service.run(make_gateway(tmp_path, backend), service.parse_chat(chat()))  # control


def test_an_unknown_profile_lists_the_known_ones(tmp_path: Path) -> None:
    """Rule: unknown_profile's message lists the profiles."""
    with pytest.raises(GatewayError, match="local") as caught:
        service.run(make_gateway(tmp_path, FakeBackend([])), service.parse_chat(chat(profile="x")))
    assert caught.value.status == 404


def _priced(mode: str) -> dict[str, Profile]:
    return {
        "local": Profile(
            "local", "fake", "fake-model", budget=Budget(0.001, mode), prices=Prices(1000.0, 1000.0)
        )
    }


def test_a_hard_budget_refuses_once_spent(tmp_path: Path) -> None:
    """Rule: hard budget -> 429 budget once today's estimate reached it."""
    backend = FakeBackend([[{"text": "x"}, {"usage": [10, 10]}]])
    gateway = make_gateway(tmp_path, backend, profiles=_priced("hard"))
    list(service.run(gateway, service.parse_chat(chat())))
    with pytest.raises(GatewayError) as caught:
        service.run(gateway, service.parse_chat(chat()))
    assert caught.value.code == "budget" and caught.value.status == 429


def test_a_soft_budget_warns_and_serves(tmp_path: Path) -> None:
    """Control (the default mode): over budget is logged, the request still served."""
    backend = FakeBackend([[{"text": "x"}, {"usage": [10, 10]}], [{"text": "y"}]])
    gateway = make_gateway(tmp_path, backend, profiles=_priced("soft"))
    list(service.run(gateway, service.parse_chat(chat())))
    found = list(service.run(gateway, service.parse_chat(chat())))
    assert found[-1][0] == "done"
    rows = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert "over_budget" not in rows[0] and rows[1]["over_budget"] is True


def test_the_usage_log_holds_no_bodies(tmp_path: Path) -> None:
    """Rule: the log has tokens, latency and status, and no prompt or answer text."""
    backend = FakeBackend([[{"text": "SECRET-ANSWER"}, {"usage": [3, 4]}]])
    events(
        tmp_path,
        backend,
        service.parse_chat(
            chat(messages=[{"role": "user", "content": "SECRET-PROMPT"}], metadata={"app": "t"})
        ),
    )
    text = (tmp_path / "usage.jsonl").read_text()
    assert "SECRET" not in text
    row = json.loads(text)
    assert row["input_tokens"] == 3 and row["status"] == "ok" and row["metadata"] == {"app": "t"}


def test_a_client_that_leaves_a_streamed_task_is_still_counted(tmp_path: Path) -> None:
    """Failure: closing the stream (a client gone, heartbeat closing its source) raised
    GeneratorExit at a yield, so the usage row was never written and the budget never saw
    the tokens. Rule: the row is written with status ``client_closed`` and the tokens known
    so far, and it counts toward the budget."""
    backend = FakeBackend([[{"usage": [10, 10]}, {"text": '{"answer": 1'}, {"text": "}"}]])
    gateway = make_gateway(tmp_path, backend, profiles=_priced("hard"))
    stream = service.run(gateway, service.parse_task(task(stream=True)))
    for name, _ in stream:
        if name == "json.delta":
            break
    stream.close()
    rows = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["status"] == "client_closed"
    assert rows[0]["input_tokens"] == 10 and rows[0]["output_tokens"] == 10
    with pytest.raises(GatewayError) as caught:
        service.run(gateway, service.parse_chat(chat()))
    assert caught.value.code == "budget"


@pytest.mark.parametrize("kind", ["task", "chat"])
def test_a_stream_whose_client_left_is_never_retried_nor_logged_ok(
    tmp_path: Path, kind: str
) -> None:
    """Failure: when the client left, its upstream was cut, and a cut upstream may end
    cleanly; the answer was then judged as if whole - a task started a schema retry nobody
    would read, a chat was logged ``ok``. Rule: once the request is released, the stream
    stops at once: one attempt, status ``client_closed``."""
    from collections.abc import Iterator

    from model_gateway import upstream
    from model_gateway.ports import Event, TextDelta, Turn

    releaser = upstream.Releaser()

    class Cut(FakeBackend):
        def turn(self, turn: Turn) -> Iterator[Event]:
            self.turns.append(turn)
            return self._events()

        def _events(self) -> Iterator[Event]:
            yield TextDelta('{"answer": ')
            releaser.release()  # the client left; the cut upstream ends without an error

    backend = Cut([])
    gateway = make_gateway(tmp_path, backend)
    request = (
        service.parse_task(task(stream=True))
        if kind == "task"
        else service.parse_chat(chat(stream=True))
    )
    token = upstream.RELEASER.set(releaser)
    try:
        list(service.run(gateway, request))
    finally:
        upstream.RELEASER.reset(token)
    rows = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert [r["status"] for r in rows] == ["client_closed"]
    assert len(backend.turns) == 1 and rows[0]["attempts"] == 1


def test_a_retry_cut_because_the_client_left_is_client_closed(tmp_path: Path) -> None:
    """Failure: when the client left while a schema retry was being opened, the cut retry
    failed as ``unreachable`` and the usage row blamed the backend. Rule: a retry that fails
    once the request is released is logged ``client_closed``."""
    from collections.abc import Iterator

    from model_gateway import upstream
    from model_gateway.ports import Event, TextDelta, Turn, Unreachable

    releaser = upstream.Releaser()

    class LeavesAtRetry(FakeBackend):
        def turn(self, turn: Turn) -> Iterator[Event]:
            self.turns.append(turn)
            return self._first() if len(self.turns) == 1 else self._cut()

        def _first(self) -> Iterator[Event]:
            yield TextDelta('{"answer": "no"}')

        def _cut(self) -> Iterator[Event]:
            releaser.release()  # the client left as the retry was opened: its connect fails
            raise Unreachable("connection shut down")
            yield TextDelta("")  # pragma: no cover - makes this a generator

    backend = LeavesAtRetry([])
    token = upstream.RELEASER.set(releaser)
    try:
        found = list(service.run(make_gateway(tmp_path, backend), service.parse_task(task())))
    finally:
        upstream.RELEASER.reset(token)
    assert len(backend.turns) == 2
    assert found[-1][0] == "error" and "client left" in found[-1][1]["message"]
    rows = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert [r["status"] for r in rows] == ["client_closed"]


# --- contract v1.1: the status event -------------------------------------------------------
def _status(found: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(d["stage"], d) for n, d in found if n == "status"]


def test_status_is_relayed_with_the_model_and_the_time_since_the_request(
    tmp_path: Path,
) -> None:
    """Rule (v1.1): a backend's stage reaches the stream as `status`, stamped with the model
    and elapsed_ms; `done` carries the backend's timings, and the usage row records them."""
    backend = FakeBackend(
        [
            [
                {"status": ["loading", {"load_estimate_ms": 900}]},
                {"status": ["prompt", {"messages": 1, "prompt_tokens": 3}]},
                {"status": ["generating", {"tokens": 0}]},
                {"text": "hi"},
                {"usage": [3, 1]},
                {"timings": [900, 40, 10]},
                {"stop": "end"},
            ]
        ]
    )
    found = events(tmp_path, backend, service.parse_chat(chat(stream=True)))
    names = [n for n, _ in found]
    assert names == ["start", "status", "status", "status", "text.delta", "usage", "done"]
    stages = _status(found)
    assert [s for s, _ in stages] == ["loading", "prompt", "generating"]
    first = stages[0][1]
    assert first["detail"] == {"model": "fake-model", "load_estimate_ms": 900}
    assert isinstance(first["elapsed_ms"], int) and first["elapsed_ms"] >= 0
    assert found[-1][1]["timings"] == {"load_ms": 900, "prompt_ms": 40, "generate_ms": 10}
    rows = [json.loads(x) for x in (tmp_path / "usage.jsonl").read_text().splitlines()]
    assert rows[0]["timings"] == {"load_ms": 900, "prompt_ms": 40, "generate_ms": 10}


def test_a_stage_is_said_at_most_about_once_a_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: one `status` per stage every STATUS_GAP seconds, however often the backend
    reports; a new stage always goes at once."""
    monkeypatch.setattr(service, "STATUS_GAP", 0.2)
    steps: list[dict[str, Any]] = [{"status": ["prompt", {}]}] * 5  # a burst: one passes
    steps += [{"sleep": 0.25}, {"status": ["prompt", {}]}]  # the gap passed: it goes
    steps += [{"status": ["generating", {"tokens": 1}]}, {"text": "a"}]  # a new stage: at once
    steps += [{"status": ["generating", {"tokens": 2}]}, {"text": "b"}, {"stop": "end"}]
    found = events(tmp_path, FakeBackend([steps]), service.parse_chat(chat(stream=True)))
    assert [s for s, _ in _status(found)] == ["prompt", "prompt", "generating"]


def test_a_schema_retry_goes_back_to_prompt_and_names_the_part(tmp_path: Path) -> None:
    """Rule: while a schema answer is written, `generating` names the top-level field being
    written (the partial's last key); a retry says `prompt` again at once."""
    first = [
        {"status": ["generating", {"tokens": 1}]},
        {"text": '{"answer": "x", '},
        {"status": ["generating", {"tokens": 2}]},
        {"stop": "end"},
    ]
    second = [
        {"status": ["prompt", {}]},
        {"status": ["generating", {"tokens": 1}]},
        {"text": '{"answer": 2}'},
        {"stop": "end"},
    ]
    found = events(tmp_path, FakeBackend([first, second]), service.parse_task(task(stream=True)))
    stages = _status(found)
    assert [s for s, _ in stages] == ["generating", "prompt", "generating"]
    assert "part" not in stages[0][1]["detail"]  # nothing written yet
    assert stages[1][1]["detail"]["messages"] == 3  # the retry's: answer and correction added
    assert found[-1][0] == "done"


def test_part_is_the_field_being_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: `part` is the last top-level key of the partial object so far."""
    monkeypatch.setattr(service, "STATUS_GAP", 0.0)
    steps = [
        {"status": ["generating", {"tokens": 1}]},
        {"text": '{"answer": 4'},
        {"status": ["generating", {"tokens": 2}]},
        {"text": "}"},
        {"stop": "end"},
    ]
    found = events(tmp_path, FakeBackend([steps]), service.parse_task(task(stream=True)))
    details = [d["detail"] for _, d in _status(found)]
    assert "part" not in details[0] and details[1]["part"] == "answer"
    assert details[1]["tokens"] == 2


def test_usage_says_the_context_of_the_last_attempt_and_the_window(tmp_path: Path) -> None:
    """Rule (v1.2): ``context_tokens`` is what the model saw on the attempt that answered (a
    retry re-sends the conversation: its input is the context, not added to the first's),
    ``context_window`` the backend's, when it can say; the v1 counts still add up."""
    backend = FakeBackend(
        [
            [{"text": '{"answer": "x"}'}, {"usage": [50, 6]}, {"stop": "end"}],
            [{"text": '{"answer": 2}'}, {"usage": [90, 5]}, {"stop": "end"}],
        ]
    )
    backend.window = 4096
    found = events(tmp_path, backend, service.parse_task(task()))
    usage = dict(found)["usage"]
    assert usage["input_tokens"] == 140 and usage["output_tokens"] == 11
    assert usage["context_tokens"] == 95 and usage["context_window"] == 4096


def test_a_backend_that_cannot_say_its_window_leaves_it_out(tmp_path: Path) -> None:
    """Control: no ``context_window(model)``, or one that fails, is no key and no failure."""

    class Failing(FakeBackend):
        def context_window(self, model: str) -> int | None:
            raise OSError("down")

    for backend in (FakeBackend([[{"text": "x"}, {"usage": [3, 1]}]]), Failing([[{"text": "x"}]])):
        usage = dict(events(tmp_path, backend, service.parse_chat(chat())))["usage"]
        assert "context_window" not in usage
