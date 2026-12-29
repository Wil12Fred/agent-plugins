"""The plugin: this app's face, as ``slack-bridge`` asks for it (:mod:`slackbridge.apps`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from slackbridge.surface import Surface

from slack_app import blocks, listeners


class SessionsApp:
    """Sessions as cards, each answer with its buttons."""

    key = "slack-app"
    commands: Mapping[str, tuple[str, str]] = {}
    """None: Slack offers an app's commands in every channel of the workspace, and they cannot be
    kept to the app's own tabs."""
    home = True

    def register(self, bolt: Any, surface: Surface) -> None:
        listeners.register(bolt, surface)

    def answer(self, session: str, text: str) -> list[dict[str, Any]]:
        return blocks.result_blocks(session, text)


APP = SessionsApp()
