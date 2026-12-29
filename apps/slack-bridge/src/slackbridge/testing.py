"""Every test runs over a fake Slack, fake engines and a fake worker, in its own home.

For the tests of this package and of the Slack apps built on it: a ``conftest`` imports the
fixtures and helpers from here. Nothing else imports it, and it needs pytest.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import slack_sdk.web.client
import slackctl.client
from agent_sessions.conversation import handle
from agent_sessions.core import Core
from agent_sessions.ports import Message
from agent_sessions.testing import FakeEngine, FakeWorker, make_core
from opscore.errors import ApiError
from opscore.output import Output, set_output
from slack_sdk.errors import SlackApiError
from slack_sdk.web.slack_response import SlackResponse

from slackbridge import config as config_mod
from slackbridge.channel import SlackChannel
from slackbridge.config import SlackConfig
from slackbridge.surface import Surface

HUMAN, STRANGER, BOT_USER = "U0OPERATOR", "U0STRANGER", "U0BRIDGEBOT"
CONTROL, ALERTS, QA = "C0CONTROL", "C0ALERTS", "C0QUESTIONS"
SID = "0a1b2c3d-0000-4000-8000-000000000001"
PARENT_TS, TS, TS2 = "1796197110.755779", "1796199999.000001", "1796200000.000002"
ENV = {
    "SLACK_BOT_TOKEN": "xoxb-test-token",
    "SLACK_APP_TOKEN": "xapp-test-token",
    "SLACK_TOKEN": "xoxp-test-token",
    "SLACK_CHANNEL_ID": CONTROL,
    "SLACK_ALLOWED_USER_IDS": HUMAN,
    "SLACK_PRIVATE_USER_ID": HUMAN,
    "SLACK_BOT_USER_ID": BOT_USER,
}


KEPT = frozenset({"PATH", "LANG", "LC_ALL", "TERM", "TMPDIR", "USER"})


@dataclass
class FakeSlack:
    """Every Web API call, and what reading finds."""

    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    threads: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    pages: list[list[dict[str, Any]]] = field(default_factory=lambda: [[]])
    failing: set[str] = field(default_factory=set)

    def call(self, client: Any, method: str, **kw: Any) -> SlackResponse:
        values: dict[str, Any] = {}
        for part in ("params", "data", "json"):
            values.update(kw.get(part) or {})
        values = {k: v for k, v in values.items() if v is not None}
        if isinstance(values.get("blocks"), str):
            values["blocks"] = json.loads(values["blocks"])
        self.calls.append((method, str(client.token)[:4], values))
        if method in self.failing:
            raise SlackApiError("scripted", {"ok": False, "error": "scripted_failure"})  # type: ignore[no-untyped-call]
        data: dict[str, Any] = {"ok": True, "ts": f"9.{len(self.calls)}"}
        if method == "conversations.replies":
            data["messages"] = self.threads.get(values["ts"], [])[: int(values["limit"])]
        elif method == "conversations.history":
            page = int(values.get("cursor") or 0)
            follow = str(page + 1) if page + 1 < len(self.pages) else ""
            data |= {"messages": self.pages[page], "response_metadata": {"next_cursor": follow}}
        elif method == "conversations.open":
            data |= {"channel": {"id": f"D{values['users']}"}}
        elif method == "auth.test":
            data |= {"user_id": HUMAN}
        return SlackResponse(
            client=client,
            http_verb="POST",
            api_url=method,
            req_args={},
            data=data,
            headers={},
            status_code=200,
        )

    def of(self, *methods: str) -> list[dict[str, Any]]:
        return [values for method, _, values in self.calls if method in methods]

    @property
    def posts(self) -> list[dict[str, Any]]:
        return self.of("chat.postMessage")


@pytest.fixture(autouse=True)
def slack(monkeypatch: pytest.MonkeyPatch) -> FakeSlack:
    """No test reaches Slack."""
    fake = FakeSlack()
    monkeypatch.setattr(
        slack_sdk.web.client.WebClient,
        "api_call",
        lambda self, method, **kw: fake.call(self, method, **kw),
    )

    def call(self: Any, method: str, args: dict[str, Any], *, reads: bool) -> dict[str, Any]:
        try:
            return dict(fake.call(self, method, params=args).data)  # type: ignore[arg-type]
        except SlackApiError as exc:
            raise ApiError(f"{method}: {exc.response['error']}") from None

    monkeypatch.setattr(slackctl.client.Slack, "call", call)
    return fake


@pytest.fixture(autouse=True)
def _own_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[None]:
    """No test reads the operator's configuration, state, sessions or keyring."""
    if request.node.get_closest_marker("integration"):
        yield
        return
    for key in list(os.environ):  # what is kept is listed: what is not cannot leak in
        if key not in KEPT and not key.startswith("PYTEST_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPSCORE_ENV_FILE", str(tmp_path / "none.env"))
    monkeypatch.setattr(config_mod, "from_keyring", lambda *_: None)
    set_output(Output())
    yield
    set_output(Output())


def make_config(**changes: str | None) -> SlackConfig:
    env = {k: v for k, v in {**ENV, **changes}.items() if v is not None}
    return config_mod.load(environ=env)


@dataclass
class Bridge:
    """Slack in front of a session manager of fakes: an event in, calls and prompts out."""

    tmp: Path
    slack: FakeSlack
    engines: list[FakeEngine] = field(default_factory=lambda: [FakeEngine("agent", sid=SID)])
    worker: FakeWorker = field(default_factory=FakeWorker)
    routes: str = ""
    env: dict[str, str | None] = field(default_factory=dict)
    channel: SlackChannel = field(init=False)
    core: Core = field(init=False)

    def __post_init__(self) -> None:
        self.restart()

    def restart(self) -> Bridge:
        env = {k: v for k, v in {**ENV, **self.env}.items() if v is not None}
        options: dict[str, Any] = {
            "state_file": str(self.tmp / "alerts.json"),
            "ledger_file": str(self.tmp / "items.json"),
            "command": "slack-bridge",
        }
        if self.routes:
            file = self.tmp / "routes.toml"
            file.write_text(self.routes)
            options["routes_file"] = str(file)
        self.channel = SlackChannel(make_config(**self.env))
        self.core = make_core(
            engines=self.engines,
            workers=[self.worker],
            channels=[self.channel],
            options=options,
            environ=env,
        )
        return self

    @property
    def surface(self) -> Surface:
        return Surface(self.core, self.channel.config, self.channel.api)

    def deliver(self, event: dict[str, Any]) -> None:
        handle(self.channel.message(event), self.channel, self.core)

    def message(self, event: dict[str, Any]) -> Message:
        return self.channel.message(event)

    @property
    def sent(self) -> list[tuple[str, str]]:
        return [(s, p) for e in self.engines for s, p, _ in e.sent if s != "new"]

    @property
    def opened(self) -> list[tuple[str, str]]:
        return [(e.key, p) for e in self.engines for s, p, _ in e.sent if s == "new"]

    @property
    def prompts(self) -> list[str]:
        return [p for _, p in self.worker.prompts]


@pytest.fixture
def bridge(tmp_path: Path, slack: FakeSlack) -> Bridge:
    return Bridge(tmp_path, slack)


def route(project: Path, **keys: Any) -> str:
    base: dict[str, Any] = {
        "name": "support",
        "channels": [ALERTS, QA],
        "trigger": "TICKET CRITICO",
        "channel_triggers": {QA: "*"},
        "ignore_users": [HUMAN],
        "session": "support-worker",
        "cwd": str(project),
        "instructions": "Haz X.",
        **keys,
    }
    lines = ["[[route]]"]
    for key, value in base.items():
        if isinstance(value, dict):
            inner = ", ".join(f"{k} = {json.dumps(v)}" for k, v in value.items())
            lines.append(f"{key} = {{ {inner} }}")
        elif value is not None:
            lines.append(f"{key} = {json.dumps(value)}")
    return "\n".join(lines) + "\n"


@pytest.fixture
def routed(tmp_path: Path, slack: FakeSlack) -> Bridge:
    """The same, with a route on two team channels."""
    return Bridge(tmp_path, slack, routes=route(tmp_path))


def event(text: str = "", **more: Any) -> dict[str, Any]:
    body = {"channel": CONTROL, "user": HUMAN, "text": text, "ts": TS, **more}
    return {k: v for k, v in body.items() if v is not None}


def reply(text: str = "", **more: Any) -> dict[str, Any]:
    return event(text, **{"thread_ts": PARENT_TS, "parent_user_id": BOT_USER, **more})


OURS = {"user": BOT_USER, "bot_id": "B0BRIDGE", "ts": PARENT_TS, "text": f"`{SID[:8]}` hola"}
"""A thread's first message, posted by the bridge, naming its session."""
