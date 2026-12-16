"""Each wait reaches the person once, and nothing is lost when a push cannot be sent."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from session_alerts import config, words
from session_alerts.cli import rows
from session_alerts.watch import Alerts, Told, Unread


def row(
    sid: str, since: float | None = 1.0, kind: str = "permission", **more: Any
) -> dict[str, Any]:
    needs = {"kind": kind, "text": "approve Bash: SECRET", "since": since}
    return {"sid": sid, "name": sid, "title": "SECRET", "needs": needs, **more}


class World:
    """The sessions, the phone and the time, each set by hand."""

    kind = "fake"

    def __init__(self, state: Path) -> None:
        self.state, self.now, self.why = state, 0.0, ""
        self.sessions: list[dict[str, Any]] | None = []
        self.sent: list[tuple[str, str]] = []
        self.said: list[str] = []
        self.start()

    def start(self, **options: Any) -> None:
        told = Told(self.state)
        self.alerts = Alerts(self.read, self, told, self.said.append, lambda: self.now, **options)

    def read(self) -> list[dict[str, Any]]:
        if self.sessions is None:
            raise Unread("down")
        return self.sessions

    def reachable(self) -> bool | None:
        return True

    def send(self, text: str, link: str = "") -> str:
        if not self.why:
            self.sent.append((text, link))
        return self.why

    def wait(self, seconds: float = 30) -> None:
        self.alerts.look()
        self.now += seconds
        self.alerts.look()


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path / "state" / "told.json")


def test_a_wait_is_told_once_and_the_next_prompt_again(world: World) -> None:
    """Rule: however often it is read, and after a restart too. Control: a second prompt of the
    same session is told, though nobody saw the session at rest between them."""
    world.sessions = [row("one")]
    world.wait()
    world.wait()
    world.start()
    world.wait()
    assert [t for t, _ in world.sent] == ["✋ one needs your approval"]
    world.sessions = [row("one", 2.0, "answer")]
    world.wait()
    assert world.sent[1][0] == "✋ one asks you something"


def test_what_is_answered_at_the_keyboard_is_not_told(world: World) -> None:
    world.sessions = [row("one")]
    world.wait(10)
    world.sessions = [{"sid": "one", "needs": None}, {"sid": "two"}]
    world.wait()
    assert world.sent == []


def test_one_that_cannot_be_sent_is_tried_again_while_it_is_needed(world: World) -> None:
    """Rule: a phone that is away loses nothing that still matters, and gets nothing that does
    not. The trouble is said once, not at each look."""
    world.sessions, world.why = [row("one"), row("two")], "away"
    world.wait()
    world.wait()
    assert world.said == ["not sent: away"]
    world.sessions, world.why = [row("two")], ""
    world.alerts.look()
    assert [t for t, _ in world.sent] == ["✋ two needs your approval"]


def test_sessions_that_cannot_be_read_are_not_sessions_at_rest(world: World) -> None:
    """Rule: one failed look must not forget what was told, or it would be told again."""
    world.sessions = [row("one")]
    world.wait()
    world.sessions = None
    world.wait()
    world.sessions = [row("one")]
    world.wait()
    assert len(world.sent) == 1 and world.said[1:] == ["the sessions were not read: down"]


def test_what_is_asked_never_leaves_the_machine(world: World) -> None:
    """Rule: a push shows on a locked screen: it has a name and a kind, not a title or a command."""
    world.start(link="app://{name}/{need}?s={sid}")
    world.sessions = [row("abcdefgh1", name="", project="/home/u/Mi Código", kind="new kind")]
    world.wait()
    assert world.sent == [
        (
            "✋ Mi Código abcdefgh waits for you",
            "app://mi-codigo-abcdefgh/waits-for-you?s=abcdefgh1",
        )
    ]


def test_many_at_once_are_one_push(world: World) -> None:
    """Rule: together when there is no link to open; with links, each has its own up to three."""
    world.sessions = [row("one"), row("two")]
    world.wait()
    assert world.sent == [("✋ 2 sessions wait for you: one, two", "")]
    world.start(link="app://{sid}", language="es")
    world.sessions = [row("three"), row("four")]
    world.wait()
    assert world.sent[1:] == [
        ("✋ three necesita tu aprobación", "app://three"),
        ("✋ four necesita tu aprobación", "app://four"),
    ]
    world.sessions = [row(str(n)) for n in range(4)]
    world.wait()
    assert world.sent[3:] == [("✋ 4 sesiones te esperan: 0, 1, 2, 3", "")]


def test_every_language_says_the_same_things() -> None:
    assert {frozenset(w) for w in words.WORDS.values()} == {frozenset(words.WORDS["en"])}


def test_the_command_answers_with_a_list_or_it_was_not_read(tmp_path: Path) -> None:
    def run(code: str) -> list[dict[str, Any]]:
        script = tmp_path / "list.py"
        script.write_text(code)
        return rows(f"{sys.executable} {script}")

    assert run('print(\'{"data": [{"sid": "a"}]}\')') == [{"sid": "a"}]
    for bad in ("raise SystemExit(3)", "print('{}')", "print('no')", "print('{\"data\": 1}')"):
        with pytest.raises(Unread):
            run(bad)


def test_the_example_configuration_loads() -> None:
    found = config.load(environ={})
    assert found["notifier"] is None and found["link"] == "" and found["language"] == "en"
