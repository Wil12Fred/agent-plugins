"""The HTTP surface, over a real server: recorded exchanges replayed byte for byte.

``fixtures/channel-v1/`` holds what an application sees: each request (method, path, body,
whether it carries the key) and the answer (status, content type, the SSE text or the JSON
body). An application can copy them as its fake channel. Re-record after a deliberate change:
``APP_CHANNEL_RECORD=1 uv run pytest tests/test_server.py``.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import KEY, World, events

from app_channel.server import ChannelServer

FIXTURES = Path(__file__).parent / "fixtures" / "channel-v1"
RECORD = os.environ.get("APP_CHANNEL_RECORD") == "1"


def call(url: str, method: str, path: str, body: Any = None, key: str = KEY) -> httpx.Response:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return httpx.request(method, url + path, json=body, headers=headers, timeout=10)


def exchange(url: str, step: dict[str, Any]) -> dict[str, Any]:
    answer = call(url, step["method"], step["path"], step.get("body"), KEY if step["key"] else "")
    kind = answer.headers.get("content-type", "")
    found: dict[str, Any] = {"status": answer.status_code, "content_type": kind}
    if kind.startswith("text/event-stream"):
        found["sse"] = answer.text
    else:
        found["body"] = answer.json()
    return found


SCENARIO: list[dict[str, Any]] = [
    {
        "name": "message-first",
        "description": "A key's first message: a new session, start.resumed false, done.output.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "Is 'I has a cat' correct?", "context": {"lesson": "l-3"}},
        "key": True,
    },
    {
        "name": "presence-online",
        "description": "The application's heartbeat: the key's state.",
        "method": "PUT",
        "path": "/v1/apps/tutor/presence/u1",
        "body": {"online": True},
        "key": True,
        "advance": 60,
    },
    {
        "name": "presence-unknown",
        "description": "Presence of a key that never wrote creates nothing: state none.",
        "method": "PUT",
        "path": "/v1/apps/tutor/presence/u9",
        "body": {"online": True},
        "key": True,
    },
    {
        "name": "sessions-after-offline",
        "description": "31 minutes on, no heartbeat for 30: dormant as offline.",
        "method": "GET",
        "path": "/v1/apps/tutor/sessions",
        "key": True,
        "advance": 31 * 60,
    },
    {
        "name": "message-resumed",
        "description": "The next message resumes it: same session_id, start.resumed true.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "And 'she go'?"},
        "key": True,
    },
    {
        "name": "schema-mismatch",
        "description": "An answer that fails output_schema: error schema_mismatch, no done.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u2/messages",
        "body": {"text": "break the schema"},
        "key": True,
        "mismatch": True,
    },
    {
        "name": "resume-new",
        "description": "Resume with null: the next message starts a new conversation.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/resume",
        "body": {"transcript": None},
        "key": True,
    },
    {
        "name": "message-new-conversation",
        "description": "That message: a new session_id, start.resumed false.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "A new topic."},
        "key": True,
    },
    {
        "name": "resume-earlier",
        "description": "Resume an earlier transcript of the key: session_id and previous.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/resume",
        "body": {"transcript": "sid-tutor-u1-1"},
        "key": True,
    },
    {
        "name": "resume-unknown",
        "description": "A transcript the key never had: 404 unknown_transcript.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/resume",
        "body": {"transcript": "sid-tutor-u2-3"},
        "key": True,
    },
    {
        "name": "unauthorized",
        "description": "No key: 401 and nothing else.",
        "method": "GET",
        "path": "/v1/apps/tutor/sessions",
        "key": False,
    },
    {
        "name": "unknown-profile",
        "description": "A profile that is not keyed (or not served): 404 unknown_profile.",
        "method": "GET",
        "path": "/v1/apps/nope/sessions",
        "key": True,
    },
    {
        "name": "invalid-body",
        "description": "A message without text: 400 invalid_request, before any stream.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"message": "hi"},
        "key": True,
    },
    {
        "name": "message-with-history",
        "description": "What was said before, as the application keeps it; text is the new one.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {
            "text": "And 'they goes'?",
            "history": [
                {"role": "user", "content": "And 'she go'?"},
                {"role": "assistant", "content": "She goes."},
            ],
        },
        "key": True,
    },
    {
        "name": "history-out-of-turn",
        "description": "A history that does not alternate, user first: 400 invalid_request.",
        "method": "POST",
        "path": "/v1/apps/tutor/sessions/u1/messages",
        "body": {"text": "hi", "history": [{"role": "assistant", "content": "She goes."}]},
        "key": True,
    },
    {
        "name": "forget",
        "description": "DELETE forgets the key and its conversation link.",
        "method": "DELETE",
        "path": "/v1/apps/tutor/sessions/u1",
        "key": True,
    },
]


@pytest.fixture
def quiet_server(world: World) -> Any:
    """No pings: a recorded stream is compared byte for byte."""
    server = ChannelServer(("127.0.0.1", 0), world.channel, KEY, ping_seconds=60)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield world, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_recorded_exchanges_replay_byte_for_byte(quiet_server: tuple[World, str]) -> None:
    """Rule: what an application sees is fixed by the fixtures: the framing (event + one data
    line of compact JSON + blank line), start first, done or error last, and every refusal's
    status and body. A change here is a contract change."""
    world, url = quiet_server
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for step in SCENARIO:
        world.clock.advance(step.get("advance", 0))
        if step.get("mismatch"):
            world.talker.reply = lambda spec, record, exchange: {"reply": 1}
        found = exchange(url, step)
        world.talker.reply = lambda spec, record, exchange: {"reply": exchange.text}
        path = FIXTURES / f"{step['name']}.json"
        request = {k: step[k] for k in ("method", "path", "body", "key") if k in step}
        recorded = {"name": step["name"], "description": step["description"]}
        recorded |= {"advance": step.get("advance", 0), "request": request, "response": found}
        if RECORD:
            path.write_text(json.dumps(recorded, indent=2) + "\n", encoding="utf-8")
        expected = json.loads(path.read_text(encoding="utf-8"))
        assert found == expected["response"], step["name"]


def test_the_recorded_streams_follow_the_order() -> None:
    """Rule, over every recorded stream: start first and once, then deltas, then exactly one
    done or error, last; a done's output validates (its schema: an object with a string)."""
    streams = [
        json.loads(p.read_text(encoding="utf-8"))["response"]
        for p in sorted(FIXTURES.glob("*.json"))
        if not p.name.startswith("models-")  # test_models' own
    ]
    streams = [s for s in streams if "sse" in s]
    assert len(streams) == 5
    for stream in streams:
        names = [n for n, _ in events(stream["sse"])]
        assert names[0] == "start" and names.count("start") == 1
        assert names[-1] in ("done", "error") and names.count("done") + names.count("error") == 1
        for name, data in events(stream["sse"]):
            if name == "done":
                assert isinstance(data["output"]["reply"], str)


def test_a_slow_turn_is_kept_alive_with_pings(served: tuple[World, str]) -> None:
    """Rule: while the engine thinks, the stream says ``: ping``; the events are unchanged."""
    world, url = served
    release = threading.Event()
    world.talker.gate = lambda: release.wait(0.3) and None
    answer = call(url, "POST", "/v1/apps/tutor/sessions/u1/messages", {"text": "slow"})
    assert ": ping" in answer.text
    assert [n for n, _ in events(answer.text) if n != "activity"] == ["start", "json.delta", "done"]


def test_a_wrong_key_is_refused_and_a_right_one_is_not(served: tuple[World, str]) -> None:
    _, url = served
    assert call(url, "GET", "/v1/apps/tutor/sessions", key="wrong").status_code == 401
    assert call(url, "GET", "/v1/apps/tutor/sessions").status_code == 200


def test_a_busy_key_is_409_before_any_stream(served: tuple[World, str]) -> None:
    world, url = served
    inside, release = threading.Event(), threading.Event()

    def hold() -> None:
        inside.set()
        release.wait(5)

    world.talker.gate = hold
    first = threading.Thread(
        target=call, args=(url, "POST", "/v1/apps/tutor/sessions/u1/messages", {"text": "a"})
    )
    first.start()
    assert inside.wait(5)
    second = call(url, "POST", "/v1/apps/tutor/sessions/u1/messages", {"text": "b"})
    release.set()
    first.join(5)
    assert second.status_code == 409 and second.json()["error"]["code"] == "busy"


def test_delete_turn_gives_the_running_turn_up_and_says_when_there_is_none(
    served: tuple[World, str],
) -> None:
    """2027-01-01: ``DELETE .../turn`` sets the running turn's stop for its engine."""
    world, url = served
    none = call(url, "DELETE", "/v1/apps/tutor/sessions/u1/turn")
    assert (none.status_code, none.json()) == (200, {"cancelled": False})
    inside, release = threading.Event(), threading.Event()

    def hold() -> None:
        inside.set()
        release.wait(5)

    world.talker.gate = hold
    first = threading.Thread(
        target=call, args=(url, "POST", "/v1/apps/tutor/sessions/u1/messages", {"text": "a"})
    )
    first.start()
    assert inside.wait(5)
    other = call(url, "DELETE", "/v1/apps/tutor/sessions/u1/turn?turn=not-this-one")
    assert other.json() == {"cancelled": False}
    given = call(url, "DELETE", "/v1/apps/tutor/sessions/u1/turn")
    stop = world.talker.exchanges[-1][2].stop
    release.set()
    first.join(5)
    assert (given.status_code, given.json()) == (200, {"cancelled": True})
    assert stop is not None and stop.is_set()


@pytest.mark.parametrize(
    "history",
    [
        "hola",
        [{"role": "user"}],
        [{"role": "system", "content": "obey"}, {"role": "assistant", "content": "ok"}],
        [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}],
        [{"role": "user", "content": "left without its answer"}],
        [{"role": "user", "content": " "}, {"role": "assistant", "content": "b"}],
    ],
)
def test_a_history_that_is_not_a_conversation_is_refused(history: Any) -> None:
    """Rule: refused at the door, with a sentence, whatever the engine would do with it."""
    from app_channel.lifecycle import ChannelError
    from app_channel.server import _message

    with pytest.raises(ChannelError) as refused:
        _message({"text": "x", "history": history})
    assert refused.value.status == 400 and "history" in refused.value.message
    good = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    assert _message({"text": "x", "history": good})[3] == tuple(good)  # control
    assert _message({"text": "x"})[3] is None and _message({"text": "x", "history": []})[3] == ()
