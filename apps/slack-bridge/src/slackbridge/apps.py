"""The Slack app's face: what the bridge asks of it, and how it is found.

The bridge connects an app and carries messages; which buttons, commands, windows and Home tab
the app has, and how an answer looks, is a package of its own, found by the entry point
``slack_bridge.apps``. It is given a :class:`~slackbridge.surface.Surface`: the sessions, who may
drive them, and Slack. Nothing here imports it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import TYPE_CHECKING, Any, Protocol

from opscore.errors import ConfigError

if TYPE_CHECKING:
    from slackbridge.surface import Surface

GROUP = "slack_bridge.apps"
NONE = "none"
"""The setting's value for an app with no face: messages only, answers as plain text."""
NOTIFY_CAP = 150
"""Slack's notification preview length: the ``text`` beside blocks is cut to it."""
Points = Callable[[], Iterable[EntryPoint]]


class App(Protocol):
    """What a Slack app's package offers."""

    key: str
    commands: Mapping[str, tuple[str, str]]
    """Each slash command it answers, without ``/``: what it does and how it is used."""
    home: bool
    """Whether it draws the Home tab."""

    def register(self, bolt: Any, surface: Surface) -> None:
        """Attach its handlers to the Bolt app. Starts nothing."""

    def answer(self, session: str, text: str) -> list[dict[str, Any]]:
        """A session's answer as Block Kit."""
        ...


def installed() -> Iterable[EntryPoint]:
    return entry_points(group=GROUP)


def find(name: str = "", points: Points = installed) -> App | None:
    """The app called ``name``; without one, the only one installed. ``None`` for ``none``.

    Raises:
        ConfigError: it is not installed, does not load, or there is none or several to choose
            from. A bridge that started without its buttons would look like a broken app.
    """
    if name == NONE:
        return None
    found = {p.name: p for p in points()}
    known = ", ".join(sorted(found)) or "none"
    if name and name not in found:
        raise ConfigError(f"the Slack app {name!r} is not installed", detail=f"installed: {known}")
    if not name and len(found) != 1:
        raise ConfigError(
            "no Slack app is installed" if not found else "several Slack apps are installed",
            detail=f"installed: {known}; install slack-app, or set `surface` (SLACK_SURFACE) to "
            f"one of them or to {NONE!r} for messages only",
        )
    point = found[name] if name else next(iter(found.values()))
    try:
        app: App = point.load()
    except Exception as exc:
        raise ConfigError(f"the Slack app {point.name!r} does not load: {exc}") from exc
    if missing := [
        m for m in ("key", "commands", "home", "register", "answer") if not hasattr(app, m)
    ]:
        raise ConfigError(f"the Slack app {point.name!r} lacks {', '.join(missing)}")
    return app
