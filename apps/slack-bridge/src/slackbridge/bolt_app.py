"""The Socket Mode listener: build the Bolt app, then run it.

``build_app()`` constructs the ``App`` and wires every handler **without opening a socket
or starting a thread**, so ``slack-bridge check`` and the unit tests can exercise the wiring
offline. ``serve()`` is the only thing that connects.

Socket Mode needs two tokens with different jobs:

* ``SLACK_BOT_TOKEN`` (``xoxb-…``) — the app's identity for every Web API call;
* ``SLACK_APP_TOKEN`` (``xapp-…``) — the app-level token that opens the WebSocket. It
  authenticates the connection, not the messages.

The control channel also needs ``channels:history``/``groups:*`` and the app ``commands`` for
the three slash commands, beyond :data:`slackbridge.config.REQUIRED_BOT_SCOPES`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from agent_sessions.ports import Message
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from slackbridge.surface import Surface

if TYPE_CHECKING:
    from slackbridge.channel import SlackChannel


def build_app(channel: SlackChannel, handler: Callable[[Message], None]) -> App:
    """Build the Bolt app with the Slack app's handlers attached. Starts nothing.

    Slack's token check is skipped at construction time so the object can be built without
    a network round-trip; the token is still required and is validated on the first call.
    """
    app = App(token=channel.config.require_bot_token(), token_verification_enabled=False)
    if channel.app is not None:
        surface = Surface(channel.core, channel.config, channel.api, channel.key, channel.label)
        channel.app.register(app, surface)

    def received(event: dict[str, Any]) -> None:
        handler(channel.message(event))

    app.event("message")(received)
    return app


def serve(channel: SlackChannel, handler: Callable[[Message], None]) -> None:
    """Run the listener until interrupted. Long-running: this call does not return."""
    app = build_app(channel, handler)
    # slack_bolt ships py.typed but leaves SocketModeHandler.start()
    # unannotated, so strict mode rejects the one call that runs the listener.
    SocketModeHandler(app, channel.config.require_app_token()).start()  # type: ignore[no-untyped-call]
