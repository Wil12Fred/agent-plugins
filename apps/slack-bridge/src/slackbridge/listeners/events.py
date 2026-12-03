"""App Home: an always-available session dashboard.

Published whenever an allowlisted user opens the bot's Home tab; anyone else sees a
refusal. The list is fetched on each open, and the in-view 🔄 Refrescar button republishes
it (handled in :mod:`slackbridge.listeners.actions`).
"""

from __future__ import annotations

from logging import Logger
from typing import Any

from slack_bolt import App
from slack_sdk import WebClient

from slackbridge.blocks import home_view
from slackbridge.surface import Surface


def register(app: App, surface: Surface) -> None:
    """Register the ``app_home_opened`` handler."""

    @app.event("app_home_opened")
    def _home(client: WebClient, event: dict[str, Any], logger: Logger) -> None:
        if event.get("tab") != "home":
            return
        user = event.get("user", "")
        try:
            if not surface.allowed(user):
                client.views_publish(
                    user_id=user,
                    view={
                        "type": "home",
                        "blocks": [
                            {
                                "type": "section",
                                "text": {"type": "mrkdwn", "text": "⛔ No autorizado."},
                            }
                        ],
                    },
                )
                return
            rows = surface.rows(live_only=True)
            client.views_publish(user_id=user, view=home_view(rows))
        except Exception as exc:
            logger.error("Error publishing home tab: %s", exc)
