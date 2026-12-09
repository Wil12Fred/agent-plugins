"""The conformance fixtures of contract v1, replayed against a real server.

Each file under ``fixtures/contract-v1/`` is a recorded exchange: the request, what the
(scripted) backend did, the SSE text of the streaming answer and the non-streaming body. A
consumer copies them as its fake gateway; here the gateway must still produce them, byte for
byte apart from the generated ``id``.

Re-record after a deliberate change (a contract change is a new version, not a re-record):
``MODEL_GATEWAY_RECORD=1 uv run pytest tests/test_contract_fixtures.py``.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import KEY, FakeBackend, make_gateway

FIXTURES = Path(__file__).parent / "fixtures" / "contract-v1"
FIXED_ID = "gw_00000000000000000000000000000000"
RECORD = os.environ.get("MODEL_GATEWAY_RECORD") == "1"
SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"enum": ["correct", "incorrect"]},
        "explanation": {"type": "string"},
    },
    "required": ["verdict", "explanation"],
    "additionalProperties": False,
}
CHAT = {
    "profile": "local",
    "system": "You are a patient tutor.",
    "messages": [
        {"role": "user", "content": "Is 'I has a cat' correct?"},
    ],
    "max_tokens": 256,
    "metadata": {"app": "example-app", "conversation_id": "c-1"},
}
TASK = {
    "profile": "local",
    "instructions": "Judge the sentence.",
    "input": {"sentence": "She go to school."},
    "schema": SCHEMA,
    "max_retries": 1,
}
VERDICT = '{"verdict": "incorrect", "explanation": "She goes: third person singular."}'

CASES: dict[str, dict[str, Any]] = {
    "chat-turn": {
        "description": "A plain conversation turn: text.delta events, done.output null.",
        "path": "/v1/chat",
        "body": CHAT,
        "backend": [
            [
                {"text": "Not quite: "},
                {"text": "'I have a cat'."},
                {"usage": [42, 9]},
                {"stop": "end"},
            ]
        ],
    },
    "schema-chat-turn": {
        "description": "A chat turn with a schema: json.delta events, done.output validated.",
        "path": "/v1/chat",
        "body": {**CHAT, "schema": SCHEMA},
        "backend": [
            [
                {"text": '{"verdict": "incorrect", '},
                {"text": '"explanation": "Use have with I."}'},
                {"usage": [60, 14]},
                {"stop": "end"},
            ]
        ],
    },
    "schema-task": {
        "description": "A structured task whose first answer fails the schema; the retry "
        "carries the errors and the second answer is returned.",
        "path": "/v1/tasks",
        "body": TASK,
        "backend": [
            [{"text": '{"verdict": "wrong"}'}, {"usage": [50, 6]}, {"stop": "end"}],
            [{"text": VERDICT}, {"usage": [90, 15]}, {"stop": "end"}],
        ],
    },
    "schema-mismatch": {
        "description": "Both attempts fail the schema: error schema_mismatch (502 / event).",
        "path": "/v1/tasks",
        "body": TASK,
        "backend": [
            [{"text": "I think it is wrong."}, {"usage": [50, 7]}, {"stop": "end"}],
            [{"text": '{"verdict": "maybe"}'}, {"usage": [80, 6]}, {"stop": "end"}],
        ],
    },
    "refusal": {
        "description": "The model declines: an error event with code refusal when streaming; "
        "a 200 body with stop_reason refusal and output null when not.",
        "path": "/v1/chat",
        "body": CHAT,
        "backend": [[{"text": "I can't help with that."}, {"usage": [40, 6]}, {"stop": "refusal"}]],
    },
    "unreachable": {
        "description": "The profile's backend does not answer: HTTP 503 before any stream.",
        "path": "/v1/chat",
        "body": CHAT,
        "backend": [[{"unreachable": "backend did not answer: connection refused"}]],
    },
}


def _normalise(text: str) -> str:
    """The id, and a status event's clock (contract v1.1), which differ on every run; and the
    usage keys of contract v1.2 (``context_tokens``, ``context_window``), which these v1
    recordings predate: a v1 consumer ignores them, so the recordings are not redone."""
    text = re.sub(r"gw_[0-9a-f]{32}", FIXED_ID, text)
    text = re.sub(r',\s*"context_(?:tokens|window)":\s*(?:\d+|null)', "", text)
    return re.sub(r'"elapsed_ms":\s*\d+', '"elapsed_ms":0', text)


def _exchange(base: str, case: dict[str, Any], stream: bool) -> dict[str, Any]:
    body = {**case["body"], "stream": stream}
    response = httpx.post(
        base + case["path"], json=body, headers={"authorization": f"Bearer {KEY}"}, timeout=10
    )
    found: dict[str, Any] = {
        "status": response.status_code,
        "content_type": response.headers["content-type"],
    }
    if response.headers["content-type"].startswith("text/event-stream"):
        found["sse"] = _normalise(response.text)
    else:
        found["body"] = json.loads(_normalise(response.text))
    return found


def _record(name: str, serve: Callable[..., str], tmp_path: Path) -> dict[str, Any]:
    case = CASES[name]
    out: dict[str, Any] = {"name": name, "description": case["description"]}
    out["request"] = {"method": "POST", "path": case["path"], "body": case["body"]}
    out["backend"] = case["backend"]
    for stream in (True, False):
        backend = FakeBackend([list(a) for a in case["backend"]])
        base = serve(make_gateway(tmp_path / str(stream), backend))
        out["stream" if stream else "response"] = _exchange(base, case, stream)
    return out


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_gateway_reproduces_each_fixture(
    name: str, serve: Callable[..., str], tmp_path: Path
) -> None:
    """Rule: what a consumer was promised (the fixture) is what the server answers."""
    path = FIXTURES / f"{name}.json"
    found = _record(name, serve, tmp_path)
    if RECORD:
        path.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    expected = json.loads(path.read_text(encoding="utf-8"))
    assert found == expected


def test_every_named_case_has_a_fixture() -> None:
    """Rule: the contract names six exchanges; each is on disk, and nothing else is."""
    assert sorted(p.stem for p in FIXTURES.glob("*.json")) == sorted(CASES)


_EVENTS = ("start", "status", "text.delta", "json.delta", "usage", "done", "error")
"""Contract v1 and the `status` event of v1.1."""


def _sse(text: str) -> list[tuple[str, Any]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = [x for x in block.split("\n") if not x.startswith(":")]
        if not lines:
            continue
        name = lines[0].removeprefix("event: ")
        assert len(lines) == 2 and lines[1].startswith("data: "), block
        out.append((name, json.loads(lines[1][6:])))
    return out


@pytest.mark.parametrize("name", sorted(CASES))
def test_each_fixture_keeps_the_contract_shape(name: str) -> None:
    """Rule: start, deltas, usage, then exactly one of done or error; errors before a stream
    are HTTP bodies {"error": {code, message, retryable}}."""
    fixture = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    stream = fixture["stream"]
    if "sse" not in stream:
        assert set(stream["body"]) == {"error"}
        assert set(stream["body"]["error"]) == {"code", "message", "retryable"}
        return
    events = _sse(stream["sse"])
    names = [n for n, _ in events]
    assert names[0] == "start" and names[-2] == "usage" and names[-1] in ("done", "error")
    assert set(names) <= set(_EVENTS) and names.count("usage") == 1
    assert set(events[0][1]) == {"id", "profile", "model", "version"}
    body = fixture["response"]["body"]
    if fixture["response"]["status"] == 200:
        assert set(body) == {"id", "profile", "model", "output", "text", "stop_reason", "usage"}
    else:
        assert set(body["error"]) == {"code", "message", "retryable"}
