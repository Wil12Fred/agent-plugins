"""Dispatch policy, listing, archive and health, against fake engines."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from opscore.errors import NotFoundError

from agent_sessions import settings as settings_mod
from agent_sessions.managed import Find, NoWorkers, Owned
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine


class Kept(NoWorkers):
    """One worker the service keeps, and the session it has."""

    def __init__(self, sid: str, name: str, kept: bool = True) -> None:
        self.sid, self.owned, self.forgotten = sid, Owned(name, kept), list[str]()

    def finder(self) -> Find:
        return lambda sid: self.owned if sid == self.sid else None

    def taken(self, name: str) -> bool:
        return name == self.owned.name

    def forget(self, name: str, sid: str) -> None:
        self.forgotten.append(name)


def make(*engines: FakeEngine, **kw: Any) -> Sessions:
    options = kw.pop("options", {})
    return Sessions(lambda: engines, settings_mod.load(options, {}), audience=lambda: "Chat", **kw)


class TestDispatch:
    def test_stop_and_close_words_act_on_the_process(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        sessions = make(engine)
        assert sessions.dispatch("abc12345 detener") == "⏹️ Interrupción enviada a abc12345 (ok)"
        assert sessions.dispatch("abc12345 Cerrar") == "🗙 Sesión abc12345 cerrada (ok)"
        assert engine.sent == [] and engine.acted == ["interrupt 7", "close 7"]

    def test_plain_sends_the_words_without_the_reply_directive(self) -> None:
        """Rule: a person reading in the session needs no channel's directive. Control: without
        plain, the directive goes as before."""
        engine = FakeEngine(sid="abc12345")
        make(engine).dispatch("abc12345 hola", plain=True)
        make(engine).dispatch("abc12345 hola")
        assert engine.sent[0] == ("abc12345", "hola", "")
        assert engine.sent[1][2].startswith("\n\n(Responde")

    def test_a_closed_session_cannot_be_stopped(self) -> None:
        engine = FakeEngine(sid="abc12345")
        assert "no está viva" in make(engine).dispatch("abc12345 stop")
        assert engine.acted == []

    @pytest.mark.parametrize(("word", "command"), [("compact", "/compact"), ("limpiar", "/clear")])
    def test_control_words_become_the_real_command(self, word: str, command: str) -> None:
        engine = FakeEngine(sid="abc12345")
        make(engine).dispatch(f"abc12345 {word}")
        assert engine.sent[0][1] == command

    def test_a_control_word_inside_a_sentence_is_an_instruction(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        make(engine).dispatch("abc12345 stop the server")
        assert engine.sent[0][1] == "stop the server" and engine.acted == []

    def test_control_words_are_configurable(self) -> None:
        engine = FakeEngine(sid="abc12345", pid=7)
        make(engine, options={"stop_words": ["ALTO"]}).dispatch("abc12345 alto")
        assert engine.acted == ["interrupt 7"]

    def test_the_engine_that_knows_the_id_gets_the_instruction(self) -> None:
        first, second = FakeEngine("a"), FakeEngine("b", sid="019ee964-x")
        assert make(first, second).dispatch("019ee964 sigue") == "b: sigue"
        assert first.sent == []
        assert second.sent == [
            (
                "019ee964-x",
                "sigue",
                "\n\n(Responde de forma concisa en español para enviar por Chat.)",
            ),
        ]

    def test_the_reply_directive_names_who_reads_it_or_is_replaced(self) -> None:
        engine = FakeEngine(sid="abc12345")
        make(engine).dispatch("abc12345 x", audience="Elsewhere")
        assert "por Elsewhere." in engine.sent[0][2]
        make(engine, options={"reply_directive": "\n(brief)"}).dispatch("abc12345 x")
        assert engine.sent[1][2] == "\n(brief)"

    def test_an_id_nobody_knows_or_that_names_two_runs_nothing(self) -> None:
        engine = FakeEngine(sids=["abc12345-1", "abc12345-2"])
        assert make(engine).dispatch("ffff0000 sigue") == "No se encontró la sesión: 'ffff0000'"
        assert "No se encontró" in make(engine).dispatch("abc12345 sigue")
        assert engine.sent == []
        make(engine).dispatch("abc12345-1 sigue")  # control
        assert len(engine.sent) == 1

    def test_empty_text_is_rejected(self) -> None:
        assert "Uso" in make().dispatch("   ")


@pytest.mark.parametrize(
    ("prompt", "key", "body"),
    [
        ("Codi revisa esto", "codi", "revisa esto"),
        ("codi: arregla", "codi", "arregla"),
        ("  Codi   con espacios  ", "codi", "con espacios"),
        ("codi", "main", "codi"),  # the bare word is a question about it
        ("codify algo", "main", "codify algo"),
        ("revisa esto", "main", "revisa esto"),
    ],
)
def test_the_first_word_chooses_the_engine(prompt: str, key: str, body: str) -> None:
    chosen = make(FakeEngine("main"), FakeEngine("codi", wake_word="codi")).for_prompt(prompt)
    assert chosen is not None and (chosen[0].key, chosen[1]) == (key, body)


def test_without_any_engine_nothing_is_started() -> None:
    assert make().for_prompt("hola") is None and make().owner("abc12345") is None
    assert make().health() == {"live": 0}


ROWS = [
    {"sid": "a", "status": "idle", "pid": 1, "title": "migrar payments", "project": "/repo"},
    {"sid": "b", "status": "busy", "pid": None, "title": "revisar lessons", "project": "/repo"},
    {"sid": "c", "status": "idle", "pid": None, "title": "vieja", "name": "named"},
    {"sid": "d", "status": "idle", "pid": None, "title": "vieja"},
]


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({}, "abcd"),
        ({"live_only": True}, "a"),
        ({"active_only": True}, "abc"),
        ({"query": "PAYMENTS repo"}, "a"),
        ({"query": "payments lessons"}, ""),
        ({"engine": "other"}, ""),
    ],
)
def test_listing_filters(kw: dict[str, Any], expected: str) -> None:
    found = make(FakeEngine("agent", rows=ROWS)).list_all(**kw)
    assert "".join(r["sid"] for r in found) == expected


def test_health_is_of_whatever_is_installed() -> None:
    one, two = FakeEngine("one", rows=ROWS), FakeEngine("two")
    two.ok = False
    assert make(one, two).health() == {"one_ok": True, "two_ok": False, "live": 1}


def test_a_workers_own_session_is_never_archived() -> None:
    """Rule: its next launch resumes it. Control: another session archives."""
    sessions = make(
        FakeEngine(sids=["abc12345-x", "def67890-x"]),
        workers=Kept("abc12345-x", "support"),
    )
    assert "es la sesión del worker `support`" in sessions.archive("abc12345")
    assert sessions.archive("def67890") == "archivada"
    assert "No se encontró" in sessions.archive("ffff0000")


def test_the_archived_sessions_are_listed_apart_and_come_back_by_their_whole_id() -> None:
    """Rule: an archived session is out of the listings, so it is found among the archived.
    Control: a live id is not one of them."""
    engine = FakeEngine(sids=["live0001-x"], archived=["abc12345-full", "def67890-full"])
    sessions = make(engine)
    assert [r["sid"] for r in sessions.archived()] == ["abc12345-full", "def67890-full"]
    assert sessions.unarchive("abc1") == "desarchivada"
    assert engine.acted == ["unarchive abc12345-full"]
    assert "No hay una sesión archivada" in sessions.unarchive("live0001")
    assert engine.acted == ["unarchive abc12345-full"]


def test_an_id_two_archived_sessions_start_with_is_not_guessed() -> None:
    engine = FakeEngine(archived=["abc12345-a", "abc12345-b"])
    assert "2 sesiones archivadas" in make(engine).unarchive("abc1")
    assert "2 sesiones archivadas" in make(engine).delete("abc1")
    assert engine.acted == []


def test_delete_reaches_a_closed_and_an_archived_session_never_a_workers() -> None:
    """Rule: a worker's next launch resumes its session, so it is never deleted.
    Control: a closed and an archived one are."""
    engine = FakeEngine(sids=["abc12345-x", "work0001-x"], archived=["def67890-x"])
    sessions = make(engine, workers=Kept("work0001-x", "support"))
    assert "es la sesión del worker `support`" in sessions.delete("work0001")
    assert sessions.delete("abc12345") == "eliminada"
    assert sessions.delete("def67890") == "eliminada"
    assert "No se encontró" in sessions.delete("ffff0000")
    assert engine.acted == ["delete abc12345-x", "delete def67890-x"]


def test_a_session_is_renamed_on_one_line_and_a_workers_never() -> None:
    """Rule: a worker is found by its name. Control: another session takes the new one."""
    engine = FakeEngine(sids=["abc12345-x", "work0001-x"])
    sessions = make(engine, workers=Kept("work0001-x", "support"))
    assert sessions.rename("abc12345", "  Pagos\nnuevos\x1b ") == (True, "renombrada")
    assert sessions.rename("work0001", "otro")[0] is False
    assert sessions.rename("ffff0000", "otro")[0] is False
    assert sessions.rename("abc12345", "support") == (
        False,
        "`support` es el nombre de un worker: elige otro.",
    )
    for bad in ("", " \n", "x" * 101):
        assert sessions.rename("abc12345", bad) == (False, "Un nombre tiene de 1 a 100 caracteres.")
    assert engine.acted == ["rename abc12345-x Pagos nuevos"]


def test_the_trusted_folders_are_the_engines_own_the_last_used_first() -> None:
    """Rule: only what a program was told to trust; one that cannot tell adds none."""
    rows = [{"sid": "a", "project": "/b", "updated_at": 5.0}, {"sid": "b", "project": "/no"}]
    one, two, three = FakeEngine("one", rows=rows), FakeEngine("two"), FakeEngine("three")
    one.trusted = lambda: ["/a", "/b"]  # type: ignore[attr-defined]
    two.trusted = lambda: ["/b", "/c"]  # type: ignore[attr-defined]
    found = make(one, two, three).folders()
    assert [(f["path"], f["engines"]) for f in found] == [
        ("/b", ["one", "two"]),
        ("/a", ["one"]),
        ("/c", ["two"]),
    ]


def test_a_closed_session_goes_on_with_the_model_asked_for_an_open_one_does_not() -> None:
    """Rule: an open session is typed into, so a model given with a message would be ignored in
    silence. Control: without a model nothing is passed on."""
    engine = FakeEngine(sid="abc12345-x")
    sessions = make(engine)
    assert "no sabe" in sessions.model_refusal("abc12345")
    engine.chooses_model = True  # type: ignore[attr-defined]
    assert sessions.model_refusal("abc12345") == ""
    sessions.dispatch("abc12345 hola", model="small")
    sessions.dispatch("abc12345 hola")
    assert engine.models_used == ["small", ""]
    engine.pid = 42
    assert "/model" in sessions.model_refusal("abc12345")


def test_an_open_session_is_switched_and_a_closed_one_is_told_apart() -> None:
    """Rule: whoever asks learns whether it was open, done or refused; never a silent no."""
    engine = FakeEngine(sid="abc12345-x")
    sessions, given = make(engine), []
    assert sessions.switch("abc12345", "big", "low")["open"] is False
    engine.pid = 42
    assert "no sabe" in sessions.switch("abc12345", "big", "low")["result"]
    engine.switch_open = lambda *a: (given.append(a), (True, "Set"))[1]  # type: ignore[attr-defined]
    assert sessions.switch("abc12345", "big", "low") == {
        "open": True,
        "switched": True,
        "result": "Set",
    }
    assert given == [("abc12345-x", "big", "low")]


def test_a_form_is_answered_by_the_engine_that_can() -> None:
    """Rule: who asks learns whether it was answered, refused or left half way."""
    engine = FakeEngine(sid="abc12345-x")
    sessions, given = make(engine), []
    assert sessions.answer("abc12345", "t1", [])["answered"] is False
    engine.answer_form = lambda *a: (given.append(a), (False, True, "look"))[1]  # type: ignore[attr-defined]
    told = sessions.answer("abc12345", "t1", [{"choices": [0]}])
    assert told == {"answered": False, "half": True, "result": "look"}
    assert given == [("abc12345-x", "t1", [{"choices": [0]}])]
    with pytest.raises(NotFoundError):
        sessions.answer("nobody00", "t1", [])


def test_a_permission_is_answered_by_the_engine_that_owns_the_session() -> None:
    """Rule: what an open session asks permission for is answered from elsewhere (2026-12-24: it
    could only be answered in its terminal), by its engine, for the call asked. Controls: an engine
    that cannot says so, and an unknown session is not found."""
    engine = FakeEngine(sid="abc12345-x")
    sessions = make(engine)
    told = sessions.approve("abc12345", "t1", True)
    assert told["done"] is False and told["allowed"] is True and told["result"]
    given: list[Any] = []
    engine.answer_permission = lambda *a: (given.append(a), (True, "ok"))[1]  # type: ignore[attr-defined]
    assert sessions.approve("abc12345", "t1", False) == {
        "done": True,
        "allowed": False,
        "result": "ok",
    }
    assert given == [("abc12345-x", "t1", False)]
    with pytest.raises(NotFoundError):
        sessions.approve("nobody00", "t1", True)


def test_the_mode_is_changed_by_the_engine_and_never_a_workers() -> None:
    """Rule: the mode told is the one read back; a worker's is its profile's."""
    engine = FakeEngine(sid="abc12345-x")
    sessions = make(engine)
    assert sessions.mode("abc12345", "plan")["changed"] is False  # this engine cannot
    engine.change_mode = lambda sid, mode: (False, "auto", "busy")  # type: ignore[attr-defined]
    assert sessions.mode("abc12345", "plan") == {"changed": False, "mode": "auto", "result": "busy"}
    with pytest.raises(NotFoundError):
        sessions.mode("nobody00", "plan")


def test_a_mode_that_is_not_changed_from_here_says_why() -> None:
    """Rule: a list that is then refused is not offered. Control: what can be changed is told as
    its engine says."""
    engine = FakeEngine(sids=["abc12345-x", "work0001-x"])
    sessions = make(engine, workers=Kept("work0001-x", "support"))
    free = {"mode": {"now": "plan", "offered": ["plan", "auto"]}}
    assert sessions.mode_words(engine, "abc12345-x")(free) == free
    assert sessions.mode_words(engine, "abc12345-x")({"steps": []}) == {"steps": []}
    kept = sessions.mode_words(engine, "work0001-x")(free)["mode"]
    assert (kept["now"], kept["offered"]) == ("plan", []) and "support" in kept["why"]
    engine.change_mode = lambda sid, mode: (True, mode, "ok")  # type: ignore[attr-defined]
    assert sessions.mode("work0001", "plan")["changed"] is False
    assert sessions.mode("abc12345", "plan")["changed"] is True


def test_an_engine_without_skills_has_none(tmp_path: Path) -> None:
    one, two = FakeEngine("one"), FakeEngine("two")
    one.skills = lambda cwd: [{"name": "a", "call": "/a"}]  # type: ignore[attr-defined]
    sessions = make(one, two)
    assert [s["call"] for s in sessions.skills(one, tmp_path)] == ["/a"]
    assert sessions.skills(two, tmp_path) == []


def test_an_open_session_is_closed_before_it_goes_never_a_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failure it comes from: an open session was refused, and read as deleted. Control: a
    worker is not even closed, and one that does not close is kept."""
    monkeypatch.setattr("agent_sessions.sessions.CLOSE_WAIT", 0.0)

    class Open(FakeEngine):
        stuck = False

        def close(self, pid: int) -> tuple[bool, str]:
            self.pid = self.pid if self.stuck else None
            return super().close(pid)

    engine = Open(sids=["abc12345-x", "work0001-x"], pid=7)
    sessions = make(engine, workers=Kept("work0001-x", "support"))
    sessions.delete("work0001", close=True)
    sessions.archive("work0001", close=True)
    assert engine.acted == []
    engine.stuck = True
    assert "sigue abierta" in sessions.delete("abc12345", close=True)
    assert engine.acted == ["close 7"]
    engine.stuck = False
    assert sessions.delete("abc12345", close=True) == "eliminada"
    assert engine.acted == ["close 7", "close 7", "delete abc12345-x"]


def test_an_engine_without_the_verbs_says_so() -> None:
    class Plain(FakeEngine):
        unarchive = None  # type: ignore[assignment]
        delete = None  # type: ignore[assignment]
        rename = None  # type: ignore[assignment]

    sessions = make(Plain("plain", sids=["abc12345-x"], archived=["def67890-x"]))
    assert sessions.unarchive("def67890") == "PLAIN no sabe desarchivar una sesión."
    assert sessions.delete("abc12345") == "PLAIN no sabe eliminar una sesión."
    assert sessions.rename("abc12345", "n") == (False, "PLAIN no sabe renombrar una sesión.")


def test_a_new_session_uses_the_configuration_unless_told(tmp_path: Path) -> None:
    engine = FakeEngine()
    sessions = make(engine, options={"new_session_cwd": str(tmp_path), "new_session_terminal": "t"})
    sessions.start(engine, "hola")
    sessions.start(engine, "hola", model="big", terminal="none", cwd=Path("/w"))
    assert engine.started == [
        {"cwd": tmp_path, "model": "", "terminal": "t"},
        {"cwd": Path("/w"), "model": "big", "terminal": "none"},
    ]


def test_an_engine_that_stops_by_itself_is_asked_and_its_refusal_is_not_done() -> None:
    """Rule: a session can be at work with no terminal, which only its engine can stop."""
    engine = FakeEngine("uno", sid="abc12345")
    sessions = make(engine)
    for told, done in (((True, "x"), True), ((False, "no"), False), (None, False)):
        engine.stop = lambda sid, told=told: told  # type: ignore[attr-defined]
        assert sessions.halt("abc12345")[0] is done
    assert sessions.halt("ffff0000")[0] is False
    assert engine.acted == []
