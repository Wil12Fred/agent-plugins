"""Every test runs over fakes, in its own home: the default files are the operator's own."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from opscore.output import Output, set_output

from agent_sessions.core import Core
from agent_sessions.ports import Message
from agent_sessions.testing import FakeChannel, FakeEngine, FakeWorker, make_core

ALERTS, QA, CONTROL = "C0ALERTS", "C0QUESTIONS", "C0CONTROL"
HUMAN, REPORTER, SELF_USER = "U0OPERATOR", "U0REPORTER", "U0SELF"
TRIGGER = "URGENT ALERT"
ALERT_TEXT = "URGENT ALERT\nTicket: ABC-123\nMotivo: no carga"
NOW = 1795564700.0
TS, TS2 = "1795564509.630819", "1795564600.000100"


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key in list(os.environ):
        old = ("GATEWAY_",)  # the name before the rename, still read
        if key.startswith(("SLACK", "AGENT_SESSIONS_", *old, "NEW_SESSION", "CODEX_", "XDG_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))
    set_output(Output())
    yield
    set_output(Output())


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir(exist_ok=True)
    return path


def route_toml(project: Path, **keys: Any) -> str:
    """One ``[[route]]`` with every required key; ``keys`` override or add (None drops)."""
    base: dict[str, Any] = {
        "name": "support",
        "channels": [ALERTS, QA],
        "trigger": TRIGGER,
        "channel_triggers": {QA: "*"},
        "ignore_users": [HUMAN],
        "session": "support-worker",
        "cwd": str(project),
        "instructions": "Haz X.",
    }
    base.update(keys)
    lines = ["[[route]]"]
    for key, value in base.items():
        if isinstance(value, dict):
            inner = ", ".join(f"{k} = {json.dumps(v)}" for k, v in value.items())
            lines.append(f"{key} = {{ {inner} }}")
        elif value is not None:
            lines.append(f"{key} = {json.dumps(value)}")
    return "\n".join(lines) + "\n"


def top(text: str, ts: str = TS, channel: str = ALERTS, user: str = REPORTER, **k: Any) -> Message:
    return Message(channel, ts, ts, user, text, **k)


def reply(
    text: str,
    ts: str = TS2,
    thread: str = TS,
    channel: str = ALERTS,
    user: str = REPORTER,
    **k: Any,
) -> Message:
    return Message(channel, ts, thread, user, text, **k)


@dataclass
class Clock:
    """Wall and monotonic time a test moves by hand."""

    now: float = NOW
    mono: float = 0.0

    def time(self) -> float:
        return self.now

    def monotonic(self) -> float:
        return self.mono

    def sleep(self, seconds: float) -> None:
        self.mono += seconds


@dataclass
class World:
    """One session manager over fakes; :meth:`restart` is a new process over the same files."""

    tmp: Path
    routes: str = ""
    engines: list[FakeEngine] = field(default_factory=list)
    worker: FakeWorker = field(default_factory=FakeWorker)
    chat: FakeChannel = field(default_factory=FakeChannel)
    options: dict[str, Any] = field(default_factory=dict)
    environ: dict[str, str] = field(default_factory=dict)
    clock: Clock = field(default_factory=Clock)
    core: Core = field(init=False)

    def __post_init__(self) -> None:
        self.restart()

    def restart(self, state: str = "alerts.json") -> World:
        settings: dict[str, Any] = {
            "control_channels": CONTROL,
            "allowed_users": [HUMAN],
            "mention_user": HUMAN,
            "state_file": str(self.tmp / state),
            "ledger_file": str(self.tmp / "items.json"),
        }
        if self.routes:
            file = self.tmp / "routes.toml"
            file.write_text(self.routes)
            settings["routes_file"] = str(file)
        self.core = make_core(
            engines=self.engines,
            workers=[self.worker],
            channels=[self.chat],
            options={**settings, **self.options},
            environ=self.environ,
            clock=self.clock.time,
            monotonic=self.clock.monotonic,
            sleep=self.clock.sleep,
        )
        return self

    def deliver(self, message: Message) -> None:
        from agent_sessions.conversation import handle

        handle(message, self.chat, self.core)

    @property
    def prompts(self) -> list[str]:
        return [p for _, p in self.worker.prompts]

    @property
    def opened(self) -> list[str]:
        return [p for e in self.engines for s, p, _ in e.sent if s == "new"]

    @property
    def sent(self) -> list[tuple[str, str]]:
        return [(s, p) for e in self.engines for s, p, _ in e.sent if s != "new"]


@pytest.fixture
def world(tmp_path: Path, project: Path) -> World:
    """A route on two channels, one engine with one session, an unclaimed control channel."""
    return World(tmp_path, route_toml(project), [FakeEngine("agent", sid="0a1b2c3d-x")])


def classify(world: World, message: Message) -> Any:
    from agent_sessions.alerts import classify as run

    route = world.core.routes.find(message.channel, world.chat.key)
    return run(message, world.chat, route, world.core.store, world.core.limits)


def prompt_of(world: World, message: Message) -> str:
    event = classify(world, message)
    assert event is not None
    return world.core.delivery.prompts.build(event, world.chat)
