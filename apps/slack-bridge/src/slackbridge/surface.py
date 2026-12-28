"""What the bridge gives a Slack app's package: the sessions, who may drive them, and Slack.

It is the contract of :mod:`slackbridge.apps`: an app is built on this and on nothing else here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_sessions.core import Core
from agent_sessions.ports import Engine
from agent_sessions.sessions import Sessions

from slackbridge import access
from slackbridge.api import SlackAPI
from slackbridge.config import SlackConfig


@dataclass(frozen=True)
class Surface:
    """The session manager's sessions, as a listener sees them."""

    core: Core
    config: SlackConfig
    api: SlackAPI
    key: str = access.SLACK
    label: str = "Slack"
    command_prefix: str = ""

    def slack(self, method: str, **args: Any) -> dict[str, Any]:
        """Call Slack as the app. An argument that is ``None`` is left out."""
        return self.api.call(method, **args)

    def command(self, name: str) -> str:
        """The slash command ``name`` as this app has it: a workspace keeps one of each name."""
        return f"/{self.command_prefix}{name}"

    @property
    def sessions(self) -> Sessions:
        return self.core.sessions

    @property
    def control_channel(self) -> str:
        return self.core.settings.control_channel(self.key)

    def direct(self, user: str) -> str:
        """The app's private conversation with ``user``: its Messages tab."""
        return self.api.dm_channel(user_id=user)

    def allowed(self, user: str | None) -> bool:
        return access.is_allowed(self.core.settings, self.config.bot_user_id, user, self.key)

    def dispatch(self, text: str) -> str:
        return self.sessions.dispatch(text, audience=self.label)

    def send(self, sid: str, command: str) -> str:
        """One of the configured control words' commands, sent as it is."""
        return self.dispatch(f"{sid} {self.core.settings[command]}")

    def rows(self, **filters: Any) -> list[dict[str, Any]]:
        """Session rows, each with the badge and the state label its engine gives it."""
        rows = self.sessions.list_all(all_projects=True, **filters)
        badges = {e.key: e.label for e in self.sessions.engines()}
        return [
            {
                **row,
                "badge": badges.get(str(row.get("engine")), str(row.get("engine") or "")),
                "label": self.sessions.status_label(row),
            }
            for row in rows
        ]

    # --- the engine a new session opens with ------------------------------------------
    @property
    def engine(self) -> Engine | None:
        return self.sessions.default_engine()

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(getattr(self.engine, "models", ()))

    def names(self) -> list[str]:
        return [e.key.capitalize() for e in self.sessions.engines()]
