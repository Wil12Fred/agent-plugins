"""Which session opened one is read from the session itself; nothing is kept on the side."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_sessions import opened_by
from agent_sessions import settings as settings_mod
from agent_sessions.sessions import Sessions
from agent_sessions.sessions_mcp import TRUST
from agent_sessions.testing import FakeEngine

MOTHER = "aaaaaaaa-1111-4222-8333-444444444444"


def said(how: str, sender: str = "me") -> str:
    return TRUST.format(sender=sender, what="opened by hand, one", how=how) + "\nlook"


OPENS = said(opened_by.OPENED.format(sid=MOTHER))


@pytest.mark.parametrize(
    ("first", "by"),
    [
        (OPENS, MOTHER),
        (OPENS.replace("\n", " "), MOTHER),  # an engine may give it as one line
        (OPENS[:1000], MOTHER),
        (said(opened_by.SENT), ""),
        ("look at this: " + OPENS, ""),
        ("hola", ""),
        ("", ""),
    ],
)
def test_rule_only_the_first_words_of_a_start_name_an_opener(first: str, by: str) -> None:
    """A message written later to a session a person opened begins almost the same, and quoting
    one is not being opened by it: either would hide that session inside another."""
    assert opened_by.opener(first) == by


def test_rule_an_engines_subagent_and_one_an_agent_opened_have_a_parent_and_no_file_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One opened with a command from inside a session was hidden in it, though a person had
    asked for it: what ran the command does not say who wanted the session."""
    engine = FakeEngine("one", sids=("byhand01",))
    engine._rows = [
        {"engine": "one", "sid": "byhand01", "opening": "hola"},
        {"engine": "one", "sid": "opened01", "opening": OPENS},
        {"engine": "one", "sid": "sub00001", "parent": "byhand01", "opening": "task"},
    ]
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.setenv(name, "opened01")
    options = {"state_file": str(tmp_path / "state" / "state.json")}
    sessions = Sessions(lambda: (engine,), settings_mod.load(options, {}))
    monkeypatch.setattr(engine, "start", lambda *a, **k: ("byhand01", "tmux", None))
    sessions.start(engine, "hola")
    rows = {r["sid"]: (r["parent"], r["opener"]) for r in sessions.list_all()}
    assert rows == {
        "byhand01": ("", ""),
        "opened01": (MOTHER, MOTHER),
        "sub00001": ("byhand01", ""),
    }
    assert all("opening" not in r for r in sessions.list_all())
    assert not list(tmp_path.rglob("*.jsonl"))
