"""Exercises said aloud: the checks, the retries and the spoken map (bookkit narrate-exercises)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bookkit import exercise_narration as en
from bookkit import workers

CHOICE = {
    "id": "ex-any",
    "type": "choice",
    "prompt": "Complete the sentence: We do not have ____ time. (some / any / many)",
    "options": [
        {"id": "A", "text": "some", "correct": False},
        {"id": "B", "text": "any", "correct": True},
        {"id": "C", "text": "many", "correct": False},
    ],
}
FILL = {
    "id": "ex-have",
    "type": "fill-blank",
    "prompt": "Complete the sentence: I ____ already sent the report.",
    "expected_answers": ["have"],
}
GOOD = {
    "ex-any": "Complete the sentence: We do not have, blank, time. Some, any or many? "
    "Option A: some. Option B: any. Option C: many.",
    "ex-have": "Complete the sentence: I, blank, already sent the report.",
}


def test_a_good_text_passes():
    assert en.check(CHOICE, GOOD["ex-any"], "en") == []
    assert en.check(FILL, GOOD["ex-have"], "en") == []


@pytest.mark.parametrize(
    "said, problem",
    [
        (
            "Complete the sentence: We do not have `____` time. Some, any or many? Option A: some. "
            "Option B: any. Option C: many.",
            "marks a voice cannot say",
        ),
        (
            "Complete the sentence: We do not have time. Some, any or many? "
            "Option A: some. Option B: any. "
            "Option C: many.",
            "blank",
        ),
        (
            "Complete the sentence: We do not have, blank, time. Option A: some. Option C: many.",
            "option B",
        ),
        (
            "We have, blank, time. Some, any or many? "
            "Option A: some. Option B: any. Option C: many.",
            "not said",
        ),
        (GOOD["ex-any"] + " The answer is any.", "never say which answer is right"),
    ],
)
def test_what_a_listener_would_miss_is_a_problem(said, problem):
    assert any(problem in one for one in en.check(CHOICE, said, "en"))


def test_the_answer_is_never_said():
    problems = en.check(FILL, "Complete the sentence: I have already sent the report.", "en")
    assert any("gives the answer away" in one for one in problems)


def test_the_worker_is_never_sent_the_answer():
    assert "correct" not in json.dumps(en.shown(CHOICE)) and "expected" not in json.dumps(
        en.shown(FILL)
    )


def bank(tmp_path: Path) -> Path:
    path = tmp_path / "exercises" / "bank.json"
    path.parent.mkdir(exist_ok=True)
    seen = {
        "id": "ex-pic",
        "type": "choice",
        "prompt": "Look at the picture.",
        "media": [{"kind": "image"}],
    }
    tiles = {
        "id": "ex-tiles",
        "type": "transform",
        "prompt": "Put the words in order.",
        "input": "tiles",
    }
    made = {
        "id": "ex-made",
        "type": "choice",
        "prompt": "A new sentence each time.",
        "template": {"slots": {}},
    }
    path.write_text(
        json.dumps(
            [
                CHOICE,
                FILL,
                seen,
                tiles,
                made,
                {"id": "ex-match", "type": "match", "prompt": "Match."},
            ]
        )
    )
    return path


def test_only_what_a_voice_can_set_is_narrated(tmp_path):
    assert [one["id"] for one in en.todo(bank(tmp_path), "en", {})] == ["ex-any", "ex-have"]
    assert [one["id"] for one in en.todo(bank(tmp_path), "en", {"type|kind": "fill-blank"})] == [
        "ex-have"
    ]


def test_only_the_failed_are_sent_again_and_one_failing_three_times_is_left_out(
    tmp_path, monkeypatch
):
    sent: list[dict[str, Any]] = []

    def fake(model, worker, request, keep=None):
        sent.append(request)
        return {
            "entries": [
                {
                    "id": one["id"],
                    "spoken": GOOD[one["id"]] if one["id"] == "ex-have" else "Nothing.",
                    "notes": None,
                }
                for one in request["exercises"]
            ]
        }

    monkeypatch.setattr(workers, "ask", fake)
    path = bank(tmp_path)
    items = en.todo(path, "en", {})
    worker = Path(__file__).resolve().parents[3] / "workers" / "exercise-narrator"
    results = en.narrate(
        path,
        "en",
        items,
        workers.Model.parse("codex:fake"),
        batch=10,
        parallel=1,
        worker=worker,
        state=tmp_path / "state",
        log=lambda _line: None,
    )
    assert [len(one["exercises"]) for one in sent] == [2, 1, 1]
    assert sent[1]["exercises"][0]["attempt"] == 2 and sent[1]["exercises"][0]["problems"]
    assert json.loads(en.map_path(path, "en").read_text()) == {"ex-have": GOOD["ex-have"]}
    assert sorted(one.name for one in en.map_path(path, "en").parent.iterdir()) == ["en.json"]
    assert {one.key: bool(one.problems) for one in results} == {"ex-have": False, "ex-any": True}
    # Narrated once, it is not narrated again; a second run on the same state takes nothing.
    assert [one["id"] for one in en.todo(path, "en", {})] == ["ex-any"]
    assert workers.Claims(tmp_path / "state" / "claims").take("ex-any") is False


def test_a_model_is_codex_or_claude():
    assert str(workers.Model.parse("codex:gpt-5.6-luna", "low")) == "codex:gpt-5.6-luna (low)"
    with pytest.raises(ValueError):
        workers.Model.parse("luna")
