"""The whole path over real HTTP: application -> this channel -> an engine -> a fake gateway.

The engine is the gateway-chat runtime (a dev dependency: nothing in ``src`` imports it), as
the session manager's routes file declares it; the gateway is the contract's own recorded
schema turn, replayed. Nothing here reaches a model.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_sessions import routes
from conftest import KEY, Clock, events
from gateway_chat.runtime import GatewayChatRuntime

from app_channel.lifecycle import Channel
from app_channel.server import ChannelServer

TURN = json.loads(
    (Path(__file__).parent / "fixtures" / "contract-v1" / "schema-chat-turn.json").read_text(
        encoding="utf-8"
    )
)
GATEWAY_KEY = "test-gateway-key"
SAID = [{"role": "user", "content": "hola"}, {"role": "assistant", "content": "buenas"}]


@pytest.fixture
def gateway() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            assert self.headers["authorization"] == f"Bearer {GATEWAY_KEY}"
            seen.append(body)
            payload = TURN["stream"]["sse"].encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()
    server.server_close()


def test_two_turns_through_a_gateway_chat_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gateway: tuple[str, list[dict[str, Any]]]
) -> None:
    """Rule: a keyed gateway-chat profile answers over the channel with the gateway's
    validated object; the second turn resumes the same conversation, with the history the
    application sends and no other;
    ``resume`` starts a new conversation (null) and switches back to the first by its id."""
    url, seen = gateway
    monkeypatch.setenv("TEST_GATEWAY_KEY", GATEWAY_KEY)
    schema = tmp_path / "verdict.schema.json"
    schema.write_text(json.dumps(TURN["request"]["body"]["schema"]), encoding="utf-8")
    instructions = tmp_path / "tutor.md"
    instructions.write_text("You are a patient tutor.", encoding="utf-8")
    text = f"""
[profile.tutor]
engine = "gateway-chat"
cwd = "{tmp_path}"
instances = 4
keyed = true
output_schema = "{schema}"
archive_offline_after = "10m"
archive_idle_after = "30m"
instructions_file = "{instructions}"
gateway_url = "{url}"
gateway_key_env = "TEST_GATEWAY_KEY"
gateway_profile = "local"
"""
    loaded = routes.parse(text, "r.toml", {"gateway-chat": GatewayChatRuntime()})
    channel = Channel.build(loaded.profiles, tmp_path / "state", Clock())
    server = ChannelServer(("127.0.0.1", 0), channel, KEY, ping_seconds=60)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1/apps/tutor"
    headers = {"Authorization": f"Bearer {KEY}"}
    try:
        first = httpx.post(
            f"{base}/sessions/learner-1/messages",
            json={"text": "Is 'I has a cat' correct?"},
            headers=headers,
            timeout=10,
        )
        second = httpx.post(
            f"{base}/sessions/learner-1/messages",
            json={"text": "And 'she go'?", "context": {"lesson": "l-3"}, "history": SAID},
            headers=headers,
            timeout=10,
        )
        listed = httpx.get(f"{base}/sessions", headers=headers, timeout=10).json()
        fresh = httpx.post(
            f"{base}/sessions/learner-1/resume", json={"transcript": None}, headers=headers
        ).json()
        third = httpx.post(
            f"{base}/sessions/learner-1/messages", json={"text": "New topic"}, headers=headers
        )
        back = httpx.post(
            f"{base}/sessions/learner-1/resume",
            json={"transcript": events(first.text)[0][1]["session_id"]},
            headers=headers,
        ).json()
        fourth = httpx.post(
            f"{base}/sessions/learner-1/messages",
            json={"text": "Where were we?"},
            headers=headers,
            timeout=10,
        )
    finally:
        server.shutdown()
        server.server_close()
    one, two = events(first.text), events(second.text)
    said = [n for n, _ in one if n != "activity"]
    assert said == ["start", "json.delta", "json.delta", "usage", "done"]
    assert one[-1][1]["output"] == {"verdict": "incorrect", "explanation": "Use have with I."}
    assert one[0][1]["resumed"] is False and two[0][1]["resumed"] is True
    assert one[0][1]["session_id"] == two[0][1]["session_id"]
    assert seen[1]["messages"][:2] == SAID and len(seen[1]["messages"]) == 3
    assert seen[1]["system"] == "You are a patient tutor."
    assert listed["sessions"][0]["key"] == "learner-1"
    assert listed["sessions"][0]["state"] == "live"
    first_id, third_id = one[0][1]["session_id"], events(third.text)[0][1]["session_id"]
    assert fresh == {"session_id": None, "previous": first_id, "model": "gateway-chat:local"}
    assert third_id != first_id and [m["role"] for m in seen[2]["messages"]] == ["user"]
    assert back == {"session_id": first_id, "previous": third_id, "model": "gateway-chat:local"}
    assert events(fourth.text)[0][1]["session_id"] == first_id
    # No history for a conversation that goes on: refused before the gateway is asked.
    assert events(fourth.text)[-1][1]["code"] == "invalid_request" and len(seen) == 3
    assert not (tmp_path / "state/tutor/keys").exists()


STAGES = [
    {"stage": "loading", "elapsed_ms": 1002, "detail": {"model": "m", "load_estimate_ms": 25179}},
    {"stage": "prompt", "elapsed_ms": 26032, "detail": {"model": "m", "messages": 1}},
    {"stage": "generating", "elapsed_ms": 39092, "detail": {"model": "m", "tokens": 1}},
]


def test_the_gateways_status_reaches_the_application(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule (contract v1.1): `status` events (loading, prompt, generating) pass from the
    gateway through the engine to the channel's stream unchanged, after `start`."""
    said = "".join(f"event: status\ndata: {json.dumps(s)}\n\n" for s in STAGES)
    start, rest = TURN["stream"]["sse"].split("\n\n", 1)
    payload = (start + "\n\n" + said + rest).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    monkeypatch.setenv("TEST_GATEWAY_KEY", GATEWAY_KEY)
    schema = tmp_path / "verdict.schema.json"
    schema.write_text(json.dumps(TURN["request"]["body"]["schema"]), encoding="utf-8")
    (tmp_path / "tutor.md").write_text("You are a patient tutor.", encoding="utf-8")
    text = f"""
[profile.tutor]
engine = "gateway-chat"
cwd = "{tmp_path}"
instances = 1
keyed = true
output_schema = "{schema}"
archive_offline_after = "10m"
archive_idle_after = "30m"
instructions_file = "{tmp_path / "tutor.md"}"
gateway_url = "http://127.0.0.1:{upstream.server_address[1]}"
gateway_key_env = "TEST_GATEWAY_KEY"
gateway_profile = "local"
"""
    loaded = routes.parse(text, "r.toml", {"gateway-chat": GatewayChatRuntime()})
    channel = Channel.build(loaded.profiles, tmp_path / "state", Clock())
    server = ChannelServer(("127.0.0.1", 0), channel, KEY, ping_seconds=60)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        answer = httpx.post(
            f"http://127.0.0.1:{server.server_address[1]}/v1/apps/tutor/sessions/u/messages",
            json={"text": "Is 'I has a cat' correct?"},
            headers={"Authorization": f"Bearer {KEY}"},
            timeout=10,
        )
    finally:
        server.shutdown()
        server.server_close()
        upstream.shutdown()
        upstream.server_close()
    found = events(answer.text)
    assert [n for n, _ in found if n != "activity"][:4] == ["start", "status", "status", "status"]
    assert [d for n, d in found if n == "status"] == STAGES
    assert found[0][1]["session_id"] and found[-1][0] == "done"
