"""One app's Socket Mode connection: build its Bolt app, then run it.

``build_app()`` constructs the ``App`` and wires every handler **without opening a socket
or starting a thread**, so ``slack-bridge check`` and the unit tests can exercise the wiring
offline. ``serve()`` is the only thing that connects.

Socket Mode needs two tokens with different jobs:

* the bot token (``xoxb-…``): the app's identity for every Web API call;
* the app-level token (``xapp-…``), which opens the WebSocket. It authenticates the connection,
  not the messages. Slack shares an app's events out between the connections opened with it, so
  each app has exactly one, here.

Every event an app takes goes to the destination its configuration names: the session manager,
or one of :mod:`slackbridge.destinations`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from agent_sessions.ports import SELF, Message
from opscore.errors import ConfigError
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from slackbridge import access, running
from slackbridge.destinations import Delivery, Sender
from slackbridge.surface import Surface

if TYPE_CHECKING:
    from slackbridge.channel import SlackChannel

RETRY_FIRST, RETRY_MAX = 5.0, 300.0
"""Seconds between attempts to connect an app that could not, doubling up to the last."""


def build_app(
    channel: SlackChannel, handler: Callable[[Message], None], sender: Sender | None = None
) -> App:
    """Build the Bolt app with the Slack app's handlers attached. Starts nothing.

    Slack's token check is skipped at construction time so the object can be built without
    a network round-trip; the token is still required and is validated on the first call.
    """
    app = App(token=channel.config.require_bot_token(), token_verification_enabled=False)
    if channel.app is not None:
        prefix = channel.spec.command_prefix if channel.spec else ""
        surface = Surface(
            channel.core, channel.config, channel.api, channel.key, channel.label, prefix
        )
        channel.app.register(app, surface)
    for kind, target in channel.events.items():
        app.event(kind)(_receiver(channel, kind, target, handler, sender))
    return app


def _receiver(
    channel: SlackChannel,
    kind: str,
    target: str,
    handler: Callable[[Message], None],
    sender: Sender | None,
) -> Callable[..., None]:
    if target == running.SESSIONS:

        def to_sessions(event: dict[str, Any]) -> None:
            handler(channel.message(event))

        return to_sessions
    if target == running.NOWHERE:
        return lambda: None
    if sender is None:
        raise ConfigError(f"{channel.key}: {kind!r} goes to {target!r}, and nothing delivers it")
    sender.destination(target)  # one that is not there stops the start, not the first event
    name = channel.spec.name if channel.spec else channel.key

    def to_destination(event: dict[str, Any], body: dict[str, Any]) -> None:
        if not _theirs(channel, event):
            return
        thread = str(event.get("thread_ts") or event.get("ts") or "")

        def reply(text: str) -> None:
            if kind == running.MESSAGE:
                channel.api.post(str(event["channel"]), text, thread_ts=thread or None)

        event_id = str(body.get("event_id") or f"{event.get('channel')}:{event.get('event_ts')}")
        sender.send(target, Delivery(name, kind, event_id, dict(event)), reply)

    return to_destination


def _theirs(channel: SlackChannel, event: dict[str, Any]) -> bool:
    """Whether an event is somebody else's, who may use the app. Its own posts are never sent:
    a destination that answers would be answering itself."""
    ours = channel.config.bot_user_id
    if access.kind(event, ours) == SELF:
        return False
    allowed = channel.core.settings.allowed(channel.key)
    user = event.get("user")  # a post by another app may name nobody, and nobody is not a person
    return not allowed or bool(user and user in allowed)


def serve(
    channel: SlackChannel,
    handler: Callable[[Message], None],
    *,
    connect: Callable[[App, str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run one app's listener until interrupted. Long-running: this call does not return.

    Alone, an app that cannot connect ends the service, and whoever runs it sees it. Beside
    others, it is tried again and the others go on.
    """
    found = running.load()
    sender = Sender(found) if found is not None else None
    wait = RETRY_FIRST
    while True:
        try:
            app = build_app(channel, handler, sender)
            (connect or _connect)(app, channel.config.require_app_token())
            return
        except Exception as exc:
            if not channel.peers:
                raise
            channel.logger.error(
                "%s is not connected: %s; trying again in %g s", channel.key, exc, wait
            )
        sleep(wait)
        wait = min(wait * 2, RETRY_MAX)


def _connect(app: App, token: str) -> None:
    # slack_bolt ships py.typed but leaves SocketModeHandler.start()
    # unannotated, so strict mode rejects the one call that runs the listener.
    SocketModeHandler(app, token).start()  # type: ignore[no-untyped-call]
