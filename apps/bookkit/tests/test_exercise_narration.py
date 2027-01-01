"""Exercises said aloud: the checks, the retries and the spoken map (bookkit narrate-exercises)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bookkit import exercise_narration as en
from bookkit import workers

CHOICE = {
    "id": "ex-bus",
    "type": "choice",
    "prompt": "Complete the sentence: The bus leaves ____ nine. (at / in / on)",
    "options": [
        {"id": "A", "text": "at", "correct": False},
        {"id": "B", "text": "in", "correct": True},
        {"id": "C", "text": "on", "correct": False},
    ],
}
FILL = {
    "id": "ex-cat",
    "type": "fill-blank",
    "prompt": "Complete the sentence: The cat ____ on the red sofa.",
    "expected_answers": ["sits"],
}
GOOD = {
    "ex-bus": "Complete the sentence: The bus leaves, blank, nine. At, in or on? "
    "Option A: at. Option B: in. Option C: on.",
    "ex-cat": "Complete the sentence: The cat, blank, on the red sofa.",
}


def test_a_good_text_passes():
    assert en.check(CHOICE, GOOD["ex-bus"], "en") == []
    assert en.check(FILL, GOOD["ex-cat"], "en") == []


@pytest.mark.parametrize(
    "said, problem",
    [
        (
            "Complete the sentence: The bus leaves `____` nine. At, in or on? Option A: at. "
            "Option B: in. Option C: on.",
            "marks a voice cannot say",
        ),
        (
            "Complete the sentence: The bus leaves nine. At, in or on? "
            "Option A: at. Option B: in. "
            "Option C: on.",
            "blank",
        ),
        (
            "Complete the sentence: The bus leaves, blank, nine. Option A: at. Option C: on.",
            "option B",
        ),
        (
            "The bus, blank, nine. At, in or on? Option A: at. Option B: in. Option C: on.",
            "not said",
        ),
        (GOOD["ex-bus"] + " The answer is in.", "never say which answer is right"),
    ],
)
def test_what_a_listener_would_miss_is_a_problem(said, problem):
    assert any(problem in one for one in en.check(CHOICE, said, "en"))


def test_the_answer_is_never_said():
    problems = en.check(FILL, "Complete the sentence: The cat sits on the red sofa.", "en")
    assert any("it says the answer" in one for one in problems)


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
    assert [one["id"] for one in en.todo(bank(tmp_path), "en", {})] == ["ex-bus", "ex-cat"]
    assert [one["id"] for one in en.todo(bank(tmp_path), "en", {"type|kind": "fill-blank"})] == [
        "ex-cat"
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
                    "spoken": GOOD[one["id"]] if one["id"] == "ex-cat" else "Nothing.",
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
    assert json.loads(en.map_path(path, "en").read_text()) == {"ex-cat": GOOD["ex-cat"]}
    assert sorted(one.name for one in en.map_path(path, "en").parent.iterdir()) == ["en.json"]
    assert {one.key: bool(one.problems) for one in results} == {"ex-cat": False, "ex-bus": True}
    # Narrated once, it is not narrated again; the one left out is free for a later run.
    assert [one["id"] for one in en.todo(path, "en", {})] == ["ex-bus"]
    assert list((tmp_path / "state" / "claims").iterdir()) == []
    again = en.narrate(
        path,
        "en",
        en.todo(path, "en", {}),
        workers.Model.parse("codex:fake"),
        worker=worker,
        state=tmp_path / "state",
        log=lambda _line: None,
    )
    assert [one.key for one in again] == ["ex-bus"] and len(sent) == 6
    # --redo sends again what is in the map.
    redone = en.narrate(
        path,
        "en",
        en.todo(path, "en", {}, redo=True),
        workers.Model.parse("codex:fake"),
        worker=worker,
        state=tmp_path / "state",
        redo=True,
        log=lambda _line: None,
    )
    assert sorted(one.key for one in redone) == ["ex-bus", "ex-cat"]


def test_a_retry_is_never_told_the_answer():
    problems = en.check(FILL, "Complete the sentence: The cat sits on the red sofa.", "en")
    assert problems and not any("sits" in one for one in problems)


def test_an_exercise_read_from_a_passage_is_not_said():
    assert not en.speakable({**CHOICE, "passage": {"text": "A story."}})
    assert not en.speakable({**CHOICE, "passage_from": "ex-other"})


def test_a_dead_runs_claim_is_taken_over_and_a_live_ones_is_not(tmp_path):
    claims = workers.Claims(tmp_path)
    (tmp_path / "ex-bus").write_text("999999999 10:00\n")
    assert claims.take("ex-bus") is True
    assert workers.Claims(tmp_path).take("ex-bus") is False  # this process holds it
    claims.release("ex-bus")
    assert claims.take("ex-bus") is True


def test_a_batch_that_fails_reports_its_items_and_frees_them(tmp_path, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("no network")

    monkeypatch.setattr(workers, "ask", broken)
    path = bank(tmp_path)
    worker = Path(__file__).resolve().parents[3] / "workers" / "exercise-narrator"
    results = en.narrate(
        path,
        "en",
        en.todo(path, "en", {}),
        workers.Model.parse("codex:fake"),
        worker=worker,
        state=tmp_path / "state",
        log=lambda _line: None,
    )
    assert all("the batch failed" in one.problems[0] for one in results) and len(results) == 2
    assert list((tmp_path / "state" / "claims").iterdir()) == []


@pytest.mark.parametrize("text", ["9", "25:00", "10:61", "ab:cd"])
def test_a_deadline_is_hh_mm(text):
    with pytest.raises(ValueError):
        workers.deadline(text)


def test_a_model_is_codex_or_claude():
    assert str(workers.Model.parse("codex:gpt-5.6-luna", "low")) == "codex:gpt-5.6-luna (low)"
    with pytest.raises(ValueError):
        workers.Model.parse("luna")
