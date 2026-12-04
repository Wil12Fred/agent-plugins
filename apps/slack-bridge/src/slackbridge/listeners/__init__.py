"""Bolt listener registration: buttons, slash commands, modals and the home tab.

``register(app, surface)`` is pure wiring: it attaches handlers and starts nothing. Messages
are not here: :func:`slackbridge.bolt_app.build_app` hands each one to the session manager.
"""

from __future__ import annotations

from slack_bolt import App

from slackbridge.listeners import actions, commands, events, views
from slackbridge.surface import Surface


def register(app: App, surface: Surface) -> None:
    """Attach every session handler to ``app``."""
    actions.register(app, surface)
    commands.register(app, surface)
    events.register(app, surface)
    views.register(app, surface)


__all__ = ["register"]
