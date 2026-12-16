"""A session that another one opened says which; one a person opened says none."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_sessions import openers
from agent_sessions import settings as settings_mod
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine


def build(tmp_path: Path) -> tuple[Sessions, FakeEngine]:
    one, two = FakeEngine("one", sids=("mother01", "child001")), FakeEngine("two", sid="other001")
    one.session_variable, two.session_variable = "ONE_ID", "TWO_ID"  # type: ignore[attr-defined]
    one._rows = [{"engine": "one", "sid": "child001"}, {"engine": "one", "sid": "s", "parent": "p"}]
    options = {"state_file": str(tmp_path / "state.json")}
    return Sessions(lambda: (one, two), settings_mod.load(options, {})), one


@pytest.mark.parametrize(
    ("ids", "by"),
    [
        ({"ONE_ID": "mother01"}, "mother01"),
        ({}, ""),
        ({"ONE_ID": "unknown9"}, ""),
        ({"ONE_ID": "mother01", "TWO_ID": "other001"}, ""),
    ],
)
def test_who_asks_is_the_session_the_process_runs_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ids: dict[str, str], by: str
) -> None:
    """Rule: one answer or none. With two programs, one inside the other, nothing says which is
    the nearer, and a wrong mother would hide a session where nobody looks."""
    for name in ("ONE_ID", "TWO_ID"):
        monkeypatch.delenv(name, raising=False)
    for name, value in ids.items():
        monkeypatch.setenv(name, value)
    sessions, engine = build(tmp_path)
    monkeypatch.setattr(engine, "start", lambda *a, **k: ("child001", "tmux", None))
    sessions.start(engine, "hola")
    rows = {r["sid"]: r["parent"] for r in sessions.list_all()}
    assert rows == {"child001": by, "s": "p"}  # what an engine says itself stays


def test_a_broken_line_or_a_disk_that_refuses_loses_only_the_note(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    openers.note(state, "a", "b")
    with openers.path(state).open("a") as handle:
        handle.write("{\n[]\n")
    openers.note(state, "c", "d")
    assert openers.read(state) == {"a": "b", "c": "d"}
    (tmp_path / "file").write_text("")
    openers.note(tmp_path / "file" / "state.json", "a", "b")
