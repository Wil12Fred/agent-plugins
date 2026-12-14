"""A channel plugin that stands for several: who uses each one, and which routes go through it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from conftest import ALERTS, route_toml
from opscore.errors import ConfigError

from agent_sessions import service
from agent_sessions.ports import EVERYBODY, Message, Operated
from agent_sessions.testing import FakeChannel, FakeEngine, FakeWorker, make_core


@dataclass
class App(FakeChannel):
    operated: Operated | None = None
    takes_messages: bool = True


@dataclass
class Plugin(FakeChannel):
    """What the entry point names."""

    apps: list[App] = field(default_factory=list)
    broken_file: str = ""

    def several(self) -> list[App]:
        if self.broken_file:
            raise ConfigError(self.broken_file)
        return self.apps


def app(name: str, control: str, *users: str, **more: Any) -> App:
    return App(key=f"chat:{name}", operated=Operated(control, frozenset(users)), **more)


def core(*apps: App, tmp: Path, text: str = "", broken: str = "") -> Any:
    options: dict[str, Any] = {
        "state_file": str(tmp / "state.json"),
        "ledger_file": str(tmp / "items.json"),
        "control_channels": "SETTINGS",
        "allowed_users": "U-SETTINGS",
    }
    if text:
        (tmp / "routes.toml").write_text(text)
        options["routes_file"] = str(tmp / "routes.toml")
    return make_core(
        engines=[FakeEngine("agent")],
        workers=[FakeWorker()],
        channels=[Plugin(apps=list(apps), broken_file=broken)],
        options=options,
        environ={},
    )


def test_each_app_says_who_uses_it_and_where_and_not_the_settings(tmp_path: Path) -> None:
    """Rule: an app's own list wins, and one that names nobody lets nobody in."""
    built = core(
        app("one", "C1", "U1"), app("two", "C2"), app("all", "C3", EVERYBODY), tmp=tmp_path
    )
    settings = built.settings
    assert [c.key for c in built.registry.channels()] == ["chat:one", "chat:two", "chat:all"]
    assert settings.control_channel("chat:one") == "C1"
    assert settings.allowed("chat:one") == {"U1"}
    assert settings.allowed("chat:two") and "U1" not in settings.allowed("chat:two")  # nobody
    assert settings.allowed("chat:all") == frozenset()  # everybody, as the manager says it
    assert settings.allowed("other") == {"U-SETTINGS"}  # control: a channel that says nothing


def test_a_message_is_answered_by_the_app_it_came_through(tmp_path: Path) -> None:
    one, two = app("one", "C1", "U1"), app("two", "C2", "U2")
    built = core(one, two, tmp=tmp_path)
    engine = built.registry.engines()[0]
    for where, user, through in (("C1", "U1", one), ("C1", "U1", two), ("C2", "U1", two)):
        service.handler(built, through)(Message(where, "1.0", "1.0", user, "hola"))
    assert len(engine.sent) == 1 and one.posts and not two.posts


def routed(project: Path, via: str) -> str:
    return route_toml(project) + (f'via = "{via}"\n' if via else "")


def test_with_two_apps_a_route_says_which_one(tmp_path: Path, project: Path) -> None:
    """Rule: both took the channel's messages, and both would have answered."""
    apps = (app("one", "C1", "U1"), app("two", "C2", "U1"))
    with pytest.raises(ConfigError, match="chat:one and chat:two could both answer"):
        core(*apps, tmp=tmp_path, text=routed(project, ""))
    with pytest.raises(ConfigError, match="no channel 'chat'"):
        core(*apps, tmp=tmp_path, text=routed(project, "chat"))
    built = core(*apps, tmp=tmp_path, text=routed(project, "chat:two"))
    assert built.routes.find(ALERTS, "chat:two") and not built.routes.find(ALERTS, "chat:one")
    core(apps[0], tmp=tmp_path, text=routed(project, ""))  # control: one app, nothing to choose
    quiet = app("two", "C2", takes_messages=False)
    core(apps[0], quiet, tmp=tmp_path, text=routed(project, ""))  # control: the other takes none


def test_two_apps_do_not_share_a_control_channel(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="same control channel, C1"):
        service.check(core(app("one", "C1", "U1"), app("two", "C1", "U1"), tmp=tmp_path))
    service.check(core(app("one", "C1", "U1"), app("two", "C2", "U1"), tmp=tmp_path))  # control


def test_a_plugin_whose_file_is_wrong_is_reported_with_the_reason(tmp_path: Path) -> None:
    built = core(tmp=tmp_path, broken="apps.toml: unknown key 'x'")
    with pytest.raises(ConfigError, match="no plugin for") as caught:
        service.check(built)
    assert "unknown key 'x'" in str(caught.value.detail)
