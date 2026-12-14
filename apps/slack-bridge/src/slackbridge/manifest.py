"""An app's manifest: what Slack has to be told for the app to do what its configuration says.

Built from what runs, never written by hand: the commands and the Home tab are the installed
package's own, the events are those the apps file sends somewhere, and the scopes are those of the
methods called. Giving Slack less makes a button do nothing with no error anywhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from slackbridge.apps import App
from slackbridge.running import MESSAGE, AppSpec

BOT_METHODS: Mapping[str, tuple[str, ...]] = {
    "auth.test": (),
    "chat.delete": ("chat:write",),
    "chat.postEphemeral": ("chat:write",),
    "chat.postMessage": ("chat:write",),
    "chat.update": ("chat:write",),
    "conversations.history": ("channels:history", "groups:history", "im:history"),
    "conversations.open": ("im:write",),
    "conversations.replies": ("channels:history", "groups:history", "im:history"),
    "users.lookupByEmail": ("users:read", "users:read.email"),
    "views.open": (),
    "views.publish": (),
}
"""Every method this package and the app's call as the bot, and the scopes it takes."""
USER_SCOPES = ("channels:history", "groups:history", "chat:write", "files:read")
"""What the worker's tools and the attachments do as the person."""
EVENTS: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    MESSAGE: (
        ("message.channels", "message.groups", "message.im"),
        ("channels:history", "groups:history", "im:history"),
    ),
    "app_mention": (("app_mention",), ("app_mentions:read",)),
    "reaction_added": (("reaction_added",), ("reactions:read",)),
    "reaction_removed": (("reaction_removed",), ("reactions:read",)),
    "member_joined_channel": (
        ("member_joined_channel",),
        ("channels:read", "groups:read"),
    ),
    "channel_created": (("channel_created",), ("channels:read",)),
    "file_shared": (("file_shared",), ("files:read",)),
}
"""What each kind of event is subscribed to as, and the scopes that takes."""


def build(name: str, app: App | None, events: Iterable[str], prefix: str = "") -> dict[str, Any]:
    """The manifest of an app called ``name`` in Slack, for ``slackctl apps.manifest.create``."""
    wanted = sorted(events)
    scopes = {s for needed in BOT_METHODS.values() for s in needed}
    scopes |= {s for kind in wanted for s in EVENTS.get(kind, ((), ()))[1]}
    subscribed = [e for kind in wanted for e in EVENTS.get(kind, ((kind,), ()))[0]]
    features: dict[str, Any] = {"bot_user": {"display_name": name, "always_online": True}}
    if app is not None and app.home:
        subscribed.append("app_home_opened")
        features["app_home"] = {
            "home_tab_enabled": True,
            "messages_tab_enabled": True,
            "messages_tab_read_only_enabled": False,
        }
    if app is not None and app.commands:
        scopes.add("commands")
        features["slash_commands"] = [
            {
                "command": f"/{prefix}{command}",
                "description": description,
                "usage_hint": usage,
                "should_escape": False,
            }
            for command, (description, usage) in app.commands.items()
        ]
    return {
        "display_information": {"name": name},
        "features": features,
        "oauth_config": {"scopes": {"bot": sorted(scopes), "user": sorted(USER_SCOPES)}},
        "settings": {
            "event_subscriptions": {"bot_events": sorted(subscribed)},
            "interactivity": {"is_enabled": app is not None},
            "org_deploy_enabled": False,
            "socket_mode_enabled": True,
            "token_rotation_enabled": False,
        },
    }


def of(spec: AppSpec, app: App | None, shown: str) -> dict[str, Any]:
    return build(shown, app, spec.events, spec.command_prefix)


def unknown(events: Iterable[str]) -> list[str]:
    """The kinds of event whose scopes this does not know: Slack's documentation says them."""
    return sorted(set(events) - set(EVENTS))
