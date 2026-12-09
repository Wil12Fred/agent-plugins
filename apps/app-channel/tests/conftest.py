"""Keyed profiles over fakes: a runtime that converses, a clock a test moves, a real server."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from agent_sessions import routes
from agent_sessions.testing import FakeConversant

from app_channel.lifecycle import Channel
from app_channel.server import ChannelServer

KEY = "test-channel-key"
SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
    "additionalProperties": False,
}


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith(("APP_CHANNEL", "AGENT_SESSIONS_", "XDG_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))


@dataclass
class Clock:
    now: float = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def profile_toml(tmp_path: Path, schema: Any = None, **keys: Any) -> str:
    path = tmp_path / "answer.schema.json"
    path.write_text(json.dumps(schema or SCHEMA), encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    base: dict[str, Any] = {
        "engine": "talker",
        "cwd": str(project),
        "instances": 2,
        "keyed": True,
        "output_schema": str(path),
        "archive_offline_after": "10m",
        "archive_idle_after": "30m",
        **keys,
    }
    return "[profile.tutor]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in base.items())


@dataclass
class World:
    channel: Channel
    talker: FakeConversant
    clock: Clock
    state: Path


@pytest.fixture
def world(tmp_path: Path) -> World:
    talker = FakeConversant()
    loaded = routes.parse(profile_toml(tmp_path), "r.toml", {"talker": talker})
    clock = Clock()
    state = tmp_path / "state"
    return World(Channel.build(loaded.profiles, state, clock), talker, clock, state)


@pytest.fixture
def served(world: World) -> Iterator[tuple[World, str]]:
    server = ChannelServer(("127.0.0.1", 0), world.channel, KEY, ping_seconds=0.05)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield world, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def events(sse_text: str) -> list[tuple[str, Any]]:
    """``(event, data)`` of an SSE body, comments skipped."""
    found = []
    for block in sse_text.split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        if not lines:
            continue
        name = lines[0].removeprefix("event: ")
        data = "\n".join(line.removeprefix("data: ") for line in lines[1:])
        found.append((name, json.loads(data)))
    return found
