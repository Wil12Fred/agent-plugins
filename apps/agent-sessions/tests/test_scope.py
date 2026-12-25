"""What a client sees: the sessions of its projects, and no trace of any other."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError, NotFoundError

from agent_sessions import events, opened_by, scope
from agent_sessions import settings as settings_mod
from agent_sessions.managed import Find, NoWorkers, Owned
from agent_sessions.scope import Scope
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine

IN, OUT = "aaaa1111-in", "bbbb2222-out"
OLD_IN, OLD_OUT = "cccc3333-in", "dddd4444-out"


class Engine(FakeEngine):
    """Every optional verb there is, so that one left open shows."""

    chooses_model = True

    def __init__(self, shop: Path, other: Path) -> None:
        super().__init__(sids=[IN, OUT], pid=7, archived=[OLD_IN, OLD_OUT])
        self.where = {IN: shop / "api", OUT: other, OLD_IN: shop, OLD_OUT: other}
        self._rows = [self.row(OUT), self.row(IN)]

    def row(self, sid: str) -> dict[str, Any]:
        row = {"engine": self.key, "sid": sid, "title": f"title {sid}", "pid": 7}
        return {**row, "project": str(self.where[sid]), "status": "busy"}

    def archived(self, limit: int) -> list[dict[str, Any]]:
        return [self.row(s) for s in self.archived_sids][:limit]

    def history(self, sid: str) -> list[dict[str, str]]:
        return [{"role": "user", "content": sid}]

    def activity(self, sid: str) -> dict[str, Any]:
        return {"running": True, "steps": [{"text": f"doing {sid}"}]}

    def open(self, sid: str, terminal: str) -> tuple[str, str]:
        self.acted.append(f"open {sid}")
        return sid, "here"

    def switch_open(self, sid: str, model: str, effort: str) -> tuple[bool, str]:
        self.acted.append(f"switch {sid}")
        return True, "ok"

    def answer_form(self, sid: str, form: str, answers: Any) -> tuple[bool, bool, str]:
        self.acted.append(f"answer {sid}")
        return True, False, "ok"

    def change_mode(self, sid: str, mode: str) -> tuple[bool, str, str]:
        self.acted.append(f"mode {sid}")
        return True, mode, "ok"

    def lookup_error(self, sid: str) -> str:
        return f"it fits {IN} and {OUT}" if sid == "both" else ""

    def trusted(self) -> list[str]:
        return [str(p) for p in {str(p) for p in self.where.values()}]

    def skills(self, cwd: Path) -> list[dict[str, str]]:
        return [{"name": "deploy"}]


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    """The second one's name begins as the first's: a path is compared by its parts."""
    shop, other = tmp_path / "shop", tmp_path / "shop-old"
    for each in (shop / "api", other):
        each.mkdir(parents=True)
    return shop, other


@pytest.fixture
def both(folders: tuple[Path, Path], tmp_path: Path) -> tuple[Engine, Sessions, Sessions]:
    """The engine, its sessions, and the same as a client of the first project sees them."""
    engine = Engine(*folders)
    options = {"state_file": str(tmp_path / "state.json"), "new_session_cwd": str(folders[1])}
    whole = Sessions(lambda: (engine,), settings_mod.load(options, {}))
    return engine, whole, whole.seen_by(Scope((folders[0].resolve(),)))


OPERATIONS: dict[str, Any] = {
    "answer": lambda s, sid: s.answer(sid, "form", {}),
    "approve": lambda s, sid: s.approve(sid, "call", True),
    "archive": lambda s, sid: s.archive(sid),
    "close": lambda s, sid: s.close(sid),
    "delete": lambda s, sid: s.delete(sid),
    "dispatch": lambda s, sid: s.dispatch(f"{sid} hola"),
    "doing": lambda s, sid: s.doing({"engine": "engine", "sid": sid, "status": "busy"}),
    "find_token": lambda s, sid: s.find_token(f"ve a {sid}"),
    "halt": lambda s, sid: s.halt(sid),
    "history": lambda s, sid: s.history(sid),
    "is_live": lambda s, sid: s.is_live(sid),
    "last_response": lambda s, sid: s.last_response(sid),
    "mode": lambda s, sid: s.mode(sid, "plan"),
    "model_refusal": lambda s, sid: s.model_refusal(sid),
    "open": lambda s, sid: s.open(sid),
    "owner": lambda s, sid: s.owner(sid),
    "rename": lambda s, sid: s.rename(sid, "otro"),
    "stop": lambda s, sid: s.stop(sid),
    "switch": lambda s, sid: s.switch(sid, "m", ""),
}
OF_ARCHIVED: dict[str, Any] = {
    "is_archived": lambda s, sid: s.is_archived(sid),
    "unarchive": lambda s, sid: s.unarchive(sid),
}
NOT_BY_ID = {
    "archived",
    "default_engine",
    "engine",
    "folders",
    "for_prompt",
    "row_of",  # by engine and id: test_a_row_outside_is_none
    "health",
    "list_all",
    "lookup_error",
    "mode_words",  # of an owner already found
    "models_in",
    "seen_by",
    "skills",
    "start",
    "start_headless",
    "start_worker",
    "startable",
    "status_label",
    "suffix",
}


def answer(do: Any, sessions: Sessions, sid: str) -> str:
    try:
        return repr(do(sessions, sid))
    except NotFoundError as exc:
        return exc.message


@pytest.mark.parametrize("name", [*OPERATIONS, *OF_ARCHIVED])
def test_one_outside_is_answered_as_one_that_does_not_exist(
    both: tuple[Engine, Sessions, Sessions], name: str
) -> None:
    """Rule: a client cannot tell a session that is not its own from none, and nothing is done to
    it. Control: the same is done to one of its own, and to this one by the operator."""
    engine, whole, client = both
    do = {**OPERATIONS, **OF_ARCHIVED}[name]
    mine, others = (OLD_IN, OLD_OUT) if name in OF_ARCHIVED else (IN, OUT)
    refused = answer(do, client, others)
    assert refused.replace(others, "X") == answer(do, client, "eeee5555-no").replace(
        "eeee5555-no", "X"
    )
    assert engine.acted == [] and engine.sent == []
    assert answer(do, client, mine) != refused
    assert answer(do, whole, others) != refused


def test_a_row_outside_is_none(both: tuple[Engine, Sessions, Sessions]) -> None:
    """Rule: the row an event carries (`row_of`) is a listing's, so a client gets none of another
    project's session. Control: its own, and the other one for the operator, are rows."""
    engine, whole, client = both
    assert client.row_of(engine, OUT) is None
    assert client.row_of(engine, IN) is not None
    assert whole.row_of(engine, OUT) is not None


def test_every_operation_is_in_the_lists_above() -> None:
    """Rule: one added later is asked the same question before it can be forgotten."""
    public = {n for n, v in vars(Sessions).items() if not n.startswith("_") and callable(v)}
    assert public == {*OPERATIONS, *OF_ARCHIVED} | NOT_BY_ID | ({"apps", "audience"} & public)


def test_listings_show_the_projects_and_everything_below(
    both: tuple[Engine, Sessions, Sessions], folders: tuple[Path, Path]
) -> None:
    """Rule: the limit counts the client's own rows. One newer than them all hid them."""
    _, whole, client = both
    assert [r["sid"] for r in client.list_all(limit=1)] == [IN]
    assert [r["sid"] for r in client.archived(limit=1)] == [OLD_IN]
    assert [r["sid"] for r in whole.list_all()] == [OUT, IN]  # control
    assert client.health()["live"] == 1
    shop, other = (str(f) for f in folders)
    assert {f["path"] for f in client.folders()} == {shop, f"{shop}/api"}
    assert other in {f["path"] for f in whole.folders()}
    assert client.skills(client.engines()[0], folders[0]) and not client.skills(
        client.engines()[0], folders[1]
    )
    assert IN in whole.lookup_error("both") and client.lookup_error("both") == ""


def test_the_session_that_opened_one_is_not_named_from_outside(
    both: tuple[Engine, Sessions, Sessions],
) -> None:
    engine, whole, client = both
    mark = opened_by.OPENED.format(sid=OUT)
    next(r for r in engine._rows if r["sid"] == IN)["opening"] = (
        f"[Message from session a, {mark}. x"
    )
    assert client.list_all()[0]["parent"] == ""
    assert next(r for r in whole.list_all() if r["sid"] == IN)["parent"] == OUT  # control


def test_a_session_whose_folder_is_unknown_is_nobodys(
    both: tuple[Engine, Sessions, Sessions],
) -> None:
    engine, whole, client = both
    engine._rows[1]["project"] = ""
    assert client.owner(IN) is None and client.list_all() == []
    assert whole.owner(IN)  # control


def test_a_new_session_opens_in_the_clients_project(
    both: tuple[Engine, Sessions, Sessions], folders: tuple[Path, Path]
) -> None:
    """Rule: the usual folder was another project's, and a message opened a session there."""
    engine, whole, client = both
    client.start(engine, "hola")
    assert engine.started[-1]["cwd"] == folders[0].resolve()
    client.start(engine, "hola", cwd=folders[0] / "api")
    assert engine.started[-1]["cwd"] == folders[0] / "api"
    sid, why, _ = client.start(engine, "hola", cwd=folders[1])
    assert sid is None and "no es de tus proyectos" in why and len(engine.started) == 2
    whole.start(engine, "hola")
    assert engine.started[-1]["cwd"] == folders[1]  # control


# --- the workers ----------------------------------------------------------------------
class One(NoWorkers):
    def __init__(self, kept: bool) -> None:
        self.kept, self.forgotten = kept, list[str]()

    def finder(self) -> Find:
        return lambda sid: Owned("desk", self.kept) if sid == IN else None

    def forget(self, name: str, sid: str) -> None:
        self.forgotten.append(name)


class Archives(FakeEngine):
    works = True

    def archive(self, sid: str) -> str:
        if self.works:
            self.archived_sids.append(sid)
        return "dicho"


@pytest.mark.parametrize(("kept", "can"), [(True, []), (False, ["close", "archive"])])
def test_what_a_client_may_do_to_a_worker(kept: bool, can: list[str]) -> None:
    """Rule: one the service keeps is not closed from a client, by the word either; one of
    several is closed and archived when its work is done. Control: the operator closes both."""
    engine = Archives(sid=IN, pid=7, rows=[{"engine": "engine", "sid": IN}])
    workers = One(kept)
    whole = Sessions(lambda: (engine,), settings_mod.load({}, {}), workers)
    client = whole.seen_by(None)
    [row] = client.list_all()
    assert (row["worker"], row["can"]) == ("desk", can)
    client.dispatch(f"{IN} cerrar")
    client.close(IN)
    assert engine.acted == ([] if kept else ["close 7", "close 7"])
    assert client.dispatch(f"{IN} hola") == "engine: hola"  # talking to it is always allowed
    assert "worker" in client.delete(IN) and not client.rename(IN, "otro")[0]
    client.archive(IN)
    assert workers.forgotten == ([] if kept else ["desk"])
    engine.acted.clear()
    whole.close(IN)
    assert engine.acted == ["close 7"]


@pytest.mark.parametrize("words", ["/exit", " /quit", "/clear", "limpiar", "!kill 1"])
def test_a_client_gives_a_kept_worker_words_and_not_orders(words: str) -> None:
    """Failure it comes from (review): `close` was refused and `/exit` was typed in. Controls:
    compact goes, so does a path inside a sentence, and the operator's order."""
    engine = FakeEngine(sid=IN, pid=7)
    whole = Sessions(lambda: (engine,), settings_mod.load({}, {}), One(kept=True))
    client = whole.seen_by(None)
    for plain in (True, False):
        assert "recibe mensajes y no comandos" in client.dispatch(f"{IN} {words}", plain=plain)
    assert engine.sent == []
    client.dispatch(f"{IN} compactar")
    client.dispatch(f"{IN} mira /etc/hosts")
    whole.dispatch(f"{IN} {words}")
    assert len(engine.sent) == 3
    other = Sessions(lambda: (engine,), settings_mod.load({}, {}), One(kept=False)).seen_by(None)
    other.dispatch(f"{IN} {words}")
    assert len(engine.sent) == 4


def test_routes_that_do_not_validate_offer_a_client_nothing() -> None:
    """Rule: whose a session is cannot be told then, and every action would be refused."""

    class Broken(NoWorkers):
        def finder(self) -> Find:
            raise ConfigError("bad routes")

    engine = FakeEngine(sid=IN, rows=[{"engine": "engine", "sid": IN}])
    whole = Sessions(lambda: (engine,), settings_mod.load({}, {}), Broken())
    assert whole.seen_by(None).list_all()[0]["can"] == []
    assert "close" in whole.list_all()[0]["can"]  # control


def test_one_that_was_not_archived_keeps_its_place() -> None:
    engine, workers = Archives(sid=IN), One(kept=False)
    engine.works = False
    Sessions(lambda: (engine,), settings_mod.load({}, {}), workers).archive(IN)
    assert workers.forgotten == []


# --- the setting ----------------------------------------------------------------------
@pytest.fixture
def index(tmp_path: Path) -> Path:
    for name in ("shop", "library"):
        (tmp_path / name / "workers").mkdir(parents=True)
        (tmp_path / name / "workers/routes.toml").write_text("")
    file = tmp_path / "projects.toml"
    file.write_text(
        "".join(f"[{n}]\npath = {json.dumps(str(tmp_path / n))}\n" for n in ("shop", "library"))
    )
    return file


def test_each_client_is_given_its_projects(index: Path, tmp_path: Path) -> None:
    given = ["chat=shop", "chat=library", "phone=shop"]
    found = settings_mod.load({"projects": given, "projects_file": str(index)}, {})
    chat, phone = scope.of(found, "chat"), scope.of(found, "phone")
    assert chat and phone and len(chat.roots) == 2 and phone.holds(tmp_path / "shop/x")
    assert not phone.holds(tmp_path / "library")
    assert scope.of(found, "other") is None  # control: nobody gave it any, as before


def test_a_name_that_is_not_there_is_refused_and_never_means_everything(index: Path) -> None:
    found = settings_mod.load({"projects": ["chat=shpo"], "projects_file": str(index)}, {})
    with pytest.raises(ConfigError, match="'shpo' is not a project"):
        scope.of(found, "chat")
    with pytest.raises(ConfigError, match="no project is given to client 'caht'"):
        scope.of(found, "caht", required=True)
    gone = settings_mod.load({"projects": ["a=b"], "projects_file": str(index) + "x"}, {})
    with pytest.raises(ConfigError, match="does not exist"):
        scope.of(gone, "a")


def test_an_event_of_another_project_is_not_told_to_a_client(
    both: tuple[Engine, Sessions, Sessions],
) -> None:
    """Rule: a client's event stream says nothing of another project's session, not even its
    id with an empty row (it told that the session exists and when it works). Control: its
    own session is told, and the operator is told of both."""
    engine, whole, client = both
    assert events.told(client, engine, OUT, "changed") is None
    own = events.told(client, engine, IN, "changed")
    assert own is not None and own["sid"] == IN and own["row"] is not None
    assert events.told(whole, engine, OUT, "changed") is not None
