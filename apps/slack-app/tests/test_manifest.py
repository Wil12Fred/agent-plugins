"""The manifest is what runs: no command, button, event or scope is missing from it."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from conftest import Bridge
from slackbridge import manifest
from slackbridge.surface import Surface

from slack_app.app import APP

APPS = Path(__file__).resolve().parents[2]


class Recorder:
    """A Bolt app that only writes down what is registered."""

    def __init__(self) -> None:
        self.seen: dict[str, list[str]] = {}

    def __getattr__(self, kind: str) -> Any:
        def register(name: str) -> Any:
            self.seen.setdefault(kind, []).append(name)
            return lambda fn: fn

        return register


def registered(bridge: Bridge, prefix: str = "") -> dict[str, list[str]]:
    bolt, plain = Recorder(), bridge.surface
    APP.register(bolt, Surface(plain.core, plain.config, plain.api, command_prefix=prefix))
    return bolt.seen


def test_every_command_and_event_the_app_answers_is_in_its_manifest(bridge: Bridge) -> None:
    """Rule: one Slack was not told about does nothing, with no error anywhere."""
    seen = registered(bridge, "x-")
    made = manifest.build("App", APP, ["message"], "x-")
    assert seen["command"] == [c["command"] for c in made["features"]["slash_commands"]]
    assert seen["command"] == ["/x-sessions", "/x-process", "/x-new"]
    assert registered(bridge)["command"] == ["/sessions", "/process", "/new"]  # control
    assert set(seen["event"]) <= set(made["settings"]["event_subscriptions"]["bot_events"])
    assert seen["action"] and seen["view"] and made["settings"]["interactivity"]["is_enabled"]


def test_the_help_shows_the_commands_this_app_has(bridge: Bridge) -> None:
    from slack_app.listeners.commands import help_text

    plain = bridge.surface
    text = help_text(Surface(plain.core, plain.config, plain.api, command_prefix="x-"))
    assert "`/x-sessions [live]" in text and "`/x-new " in text and "`/sessions" not in text


def test_every_method_called_has_its_scopes_in_the_manifest() -> None:
    """Rule: a new call whose scope nobody asked for fails for the first person who needs it."""
    called: set[str] = set()
    for package in ("slack-app/src", "slack-bridge/src/slackbridge"):
        for path in (APPS / package).rglob("*.py"):
            if path.name in ("manifest.py", "testing.py"):
                continue
            found = re.findall(
                r'"((?:auth|chat|conversations|files|reactions|users|views)\.[a-zA-Z.]+)"',
                path.read_text(encoding="utf-8"),
            )
            called |= set(found)
    assert "views.open" in called and "conversations.replies" in called  # control: it finds them
    assert called <= set(manifest.BOT_METHODS), called - set(manifest.BOT_METHODS)
