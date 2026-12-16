"""An open session gets another model as a person would give it, and the person's default stays."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from claude_sessions import live, paths, switch, transcripts

SID = "11111111-2222-3333-4444-555555555555"
SETTINGS = {
    "model": "opus",
    "effortLevel": "high",
    "modelSettings": {"a": {"autoCompactWindow": 5}, "b": {"effortLevel": "max"}},
    "other": 1,
}


class Program:
    """What Claude Code does with each line: it asks once, answers, and changes the default."""

    def __init__(self, folder: Path) -> None:
        self.typed: list[str] = []
        self.asks, self.mute = False, False
        self.transcript = folder / f"{SID}.jsonl"
        self.settings = paths.CLAUDE_HOME / "settings.json"
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps(SETTINGS))
        self.says("assistant", "claude-opus-5-5")

    def says(self, kind: str, text: str) -> None:
        message = {"content": text, "model": text, "usage": {"input_tokens": 1}}
        with self.transcript.open("a") as out:
            out.write(json.dumps({"type": kind, "message": message}) + "\n")

    def send(self, pid: int, text: str, **_: Any) -> tuple[bool, str]:
        self.typed.append(text)
        waiting = [t for t in self.typed if t]
        if self.mute or (self.asks and text):
            return True, "ok"
        name, value = waiting[-1].split()
        now = json.loads(self.settings.read_text())
        if name == "/model":
            now["model"] = value
        else:
            now["modelSettings"]["a"]["effortLevel"] = value
        now["added"] = True  # something of its own, written meanwhile
        self.settings.write_text(json.dumps(now))
        told = f"Set {name[1:]} to `{value}` and saved as your default for new sessions"
        self.says("user", f"<local-command-stdout>{told}</local-command-stdout>")
        return True, "ok"


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Program:
    made = Program(tmp_path)
    monkeypatch.setattr(live, "live_pid", lambda sid: 7)
    monkeypatch.setattr(live, "is_busy", lambda sid: False)
    monkeypatch.setattr(live, "send_live", made.send)
    monkeypatch.setattr(transcripts, "find_session", lambda sid: made.transcript)
    for name, value in (("STEP", 0.01), ("ASKED_AFTER", 0.05), ("PATIENCE", 0.3)):
        monkeypatch.setattr(switch, name, value)
    return made


def test_both_are_typed_and_the_persons_default_is_put_back(program: Program) -> None:
    """Rule: choosing for one session must not choose for every new one; what else the program
    wrote in the file stays."""
    done, words = switch.switch_open(SID, "haiku", "low")
    assert (done, words) == (True, "Set model to haiku Set effort to low")
    assert program.typed == ["/model haiku", "/effort low"]
    assert json.loads(program.settings.read_text()) == {**SETTINGS, "added": True}


def test_the_question_is_answered_and_silence_is_said(program: Program) -> None:
    """Rule: "Switch model?" is settled with one Enter; with no answer it never says done."""
    program.asks = True
    assert switch.switch_open(SID, "haiku")[0] is True
    assert program.typed == ["/model haiku", ""]
    program.mute = True
    assert switch.switch_open(SID, "opus")[0] is False


def test_nothing_is_typed_where_it_would_do_harm(
    program: Program, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a line of its own, a local model, or a session at work: refused, and nothing typed."""
    for model, effort in (("haiku\nrm", ""), ("qwen:30b", ""), ("", "huge")):
        assert switch.switch_open(SID, model, effort)[0] is False
    monkeypatch.setattr(live, "is_busy", lambda sid: True)
    assert switch.switch_open(SID, "haiku")[0] is False
    assert program.typed == []
