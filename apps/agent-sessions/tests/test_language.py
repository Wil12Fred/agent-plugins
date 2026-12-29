"""What a plugin says reaches the reader in their language, and an answer is never touched."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from conftest import CONTROL, World, reply, top
from opscore.errors import ConfigError
from opscore.said import Said, said

from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeEngine
from agent_sessions.texts import Texts


class Speaker(FakeEngine):
    texts = {"es": {"s.closed": "cerrada: {why}", "s.inner": "porque {n}", "s.bad": "{absent}"}}

    def __init__(self) -> None:
        super().__init__("agent", sid="0a1b2c3d-x", pid=7)
        self.says: str = "plain"
        self.errors: dict[str, str] = {}

    def dispatch(self, sid: str, instruction: str, **_: object) -> str:
        return self.says

    def close(self, pid: int) -> tuple[bool, str]:
        return False, self.says

    def archive(self, sid: str) -> str:
        return self.says

    def lookup_error(self, sid: str) -> str:
        return self.errors.get(sid, "")


CLOSED = said("closed: {why}", "s.closed", why=said("because {n}", "s.inner", n=3))


@pytest.fixture
def speaker(world: World) -> Speaker:
    engine = Speaker()
    world.engines = [engine]
    world.restart()
    return engine


def test_every_result_of_an_engine_is_rendered(world: World, speaker: Speaker) -> None:
    """Rule: by code and parameters, nested ones too; never by matching on the English."""
    speaker.says = CLOSED
    sessions = world.core.sessions
    for out in (sessions.dispatch("0a1b2c3d hola"), sessions.close("0a1b2c3d")):
        assert out == "cerrada: porque 3"
    assert sessions.archive("0a1b2c3d") == "cerrada: porque 3"


def test_an_answer_is_left_exactly_as_it_is(world: World, speaker: Speaker) -> None:
    """Control: the same words without a code are somebody's answer."""
    speaker.says = "closed: because 3 {x}"
    assert world.core.sessions.dispatch("0a1b2c3d hola") == "closed: because 3 {x}"


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (Said("no template", "s.unknown"), "no template"),
        (Said("a template that cannot be filled", "s.bad"), "a template that cannot be filled"),
    ],
)
def test_a_sentence_that_cannot_be_rendered_is_read_in_english(value: Said, shown: str) -> None:
    assert Texts().say(value, Speaker()) == shown


def test_configuration_replaces_a_plugins_sentence_and_the_language(world: World) -> None:
    mine = Texts({"s.inner": "pues {n}"})
    assert mine.say(CLOSED.params["why"], Speaker()) == "pues 3"
    assert Texts(language="en").say(CLOSED, Speaker()) == "closed: because 3"
    with pytest.raises(ConfigError, match="s.inner"):
        Texts({"s.inner": 3})


def test_the_command_in_an_advice_is_the_gateways(world: World) -> None:
    """Rule: the plugin does not know which program its reader runs."""
    world.options = {"command": "bridge"}
    world.restart()
    world.worker.texts = {"es": {"w.advice": "corre `{command} worker restart`"}}  # type: ignore[attr-defined]
    world.worker.outcome = Outcome("conflict", "x", advice=Said("run it", "w.advice"))
    world.deliver(top("URGENT ALERT\nTicket: ABC-1"))
    assert world.chat.posts[-1]["text"].endswith("Acción: corre `bridge worker restart`")


# --- ambiguous ids ----------------------------------------------------------------
def test_an_ambiguous_id_reaches_the_person_as_such(world: World, speaker: Speaker) -> None:
    """Rule: "not found" sent somebody looking for a session that was there twice. Control: an
    unknown id is still not found."""
    speaker.errors = {"deadbeef": "fits two"}
    assert world.core.sessions.dispatch("deadbeef hola") == "fits two"
    assert world.core.sessions.stop("deadbeef") == "fits two"
    assert world.core.sessions.dispatch("feedbeef hola").startswith("No se encontró")


def test_an_ambiguous_id_in_a_thread_with_no_session_is_answered(
    world: World, speaker: Speaker
) -> None:
    """Rule: silence there read as a dead bridge. Control: prose and a short word stay silent."""
    speaker.errors = {"deadbeef": "fits two", "de": "fits nine"}
    for text in ("hola a todos", "de nuevo", "deadbeef sigue"):
        world.deliver(reply(text, channel=CONTROL, user="U0OPERATOR", ts=f"17{len(text)}.1"))
    assert [p["text"] for p in world.chat.posts] == ["fits two"]


# --- waiting for a person -----------------------------------------------------------
DIALOG = Outcome("busy", "a dialog is open", advice="answer it")


def test_a_worker_waiting_for_a_person_is_announced_and_its_queue_is_delivered_later(
    world: World,
) -> None:
    """Rule: once per episode, saying what is queued and that nothing is lost; when it clears
    the queue goes out. Nobody was told, and the queue grew behind a dialog for hours."""
    world.worker.outcome = DIALOG
    world.deliver(top("URGENT ALERT\nTicket: ABC-1"))
    world.core.delivery.drain()
    [post] = world.chat.posts
    assert post["channel"] == CONTROL
    assert "En cola (1)" in post["text"] and "se entregarán solos" in post["text"]
    assert "a dialog is open" in post["text"] and "answer it" in post["text"]
    world.worker.outcome = Outcome("inject")
    assert world.core.delivery.drain() == {"support-worker": "inject"}
    assert len(world.prompts) == 1 and world.core.store.pending("support-worker") == []


def test_an_ordinary_busy_worker_is_not_announced(world: World) -> None:
    """Control: a turn in progress ends by itself."""
    world.worker.outcome = Outcome("busy", "mid-turn")
    world.deliver(top("URGENT ALERT\nTicket: ABC-1"))
    assert world.chat.posts == []


# --- other contracts with a channel --------------------------------------------------
def test_a_new_sessions_notification_shows_its_answer(world: World) -> None:
    """Rule: the line that says where the session is would be the whole preview."""
    world.deliver(top("hola", channel=CONTROL, user="U0OPERATOR"))
    assert world.chat.posts[-1]["text"].startswith("🆕 *Sesión nueva*")
    assert world.chat.previews[-1] == "hecho"


def test_text_read_out_of_an_email_is_never_an_order(tmp_path: Path) -> None:
    """Rule: with an open allowlist a forwarded email opened a session with its subject."""
    mail = top("do this", channel=CONTROL, user="U0MAIL", email=True)
    for message, opened in ((mail, []), (replace(mail, email=False), ["do this"])):
        world = World(
            tmp_path, engines=[FakeEngine("agent", sid="0a1b2c3d-x")], options={"allowed_users": []}
        )
        world.deliver(message)
        assert world.opened == opened


def test_a_channel_with_a_surface_of_its_own_is_given_the_core(world: World) -> None:
    bound: list[object] = []
    world.chat.bind = bound.append  # type: ignore[attr-defined]
    world.restart()
    assert bound == [world.core.seen_by("chat")]


@pytest.mark.parametrize("text", ["{items.x}", "{items[0]}", "{why:{absent}}", "{absent}"])
def test_a_replacement_may_use_only_its_own_names(text: str) -> None:
    """Rule: also inside a format spec, where the first check did not look."""
    with pytest.raises(ConfigError):
        Texts({"worker_waiting": text})


def test_a_replacement_that_cannot_be_filled_falls_back_instead_of_raising() -> None:
    """Rule: a notice must not fail the moment it is needed. Control: one that can is used."""
    assert Texts({"not_found": "{sid:d}"})("not_found", sid="x") == "No se encontró la sesión: 'x'"
    assert Texts({"not_found": "nada: {sid:>3}"})("not_found", sid="x") == "nada:   x"


@pytest.mark.parametrize("template", ["{n.absent}", "{n[k]}", "{n:d} {n!r:d}", "{0}"])
def test_a_plugins_template_that_cannot_be_filled_is_read_in_english(template: str) -> None:
    assert Texts({"s.inner": template}).say(CLOSED.params["why"], Speaker()) == "because 3"
