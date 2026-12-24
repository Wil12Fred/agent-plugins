"""What a session writes to keep the person told while it works is shown as its words."""

from __future__ import annotations

import json
from typing import Any

import pytest

from claude_sessions import activity, archive, paths, transcripts

SID = "41111111-2222-3333-4444-555555555555"
TOLD = "Encontré la causa."


def _assistant(uuid: str, block: dict[str, Any], **marks: Any) -> dict[str, Any]:
    return {
        "type": "assistant",
        "uuid": uuid,
        "timestamp": "2026-12-24T16:38:00.000Z",
        "message": {"role": "assistant", "content": [block]},
        **marks,
    }


RECORDS = [
    {
        "type": "user",
        "uuid": "u1",
        "timestamp": "2026-12-24T16:37:00.000Z",
        "message": {"role": "user", "content": "mira"},
    },
    _assistant("r1", {"type": "thinking", "thinking": "", "signature": "s"}),
    _assistant(
        "t1", {"type": "thinking", "thinking": TOLD, "signature": "s"}, staysIfReplyIsCut=True
    ),
    _assistant("h1", {"type": "thinking", "thinking": "reasoning shown", "signature": "s"}),
    _assistant("w1", {"type": "text", "text": "Listo."}),
]


@pytest.fixture
def transcript() -> None:
    folder = paths.PROJECTS / "-home-u-demo"
    folder.mkdir(parents=True)
    (folder / f"{SID}.jsonl").write_text("\n".join(json.dumps(r) for r in RECORDS) + "\n")


def test_its_words_while_it_works_are_steps_and_its_reasoning_is_not(transcript: None) -> None:
    """Rule: Claude Code 2.1.358 keeps what it writes to keep the person told as a ``thinking``
    block with its text, in a record marked ``staysIfReplyIsCut``; measured on 2026-12-24, the
    app showed none of it. The control: its reasoning, empty or not, without the mark, is not
    shown."""
    texts = [s["text"] for s in activity.activity(SID)["steps"] if s["kind"] == "text"]
    assert texts == [TOLD, "Listo."]


def test_the_history_has_them_too_though_the_sdk_leaves_the_mark_out(
    transcript: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the SDK gives each record's ``uuid`` and not ``staysIfReplyIsCut``: the mark is read
    from the transcript."""
    bare = [{k: r[k] for k in ("type", "uuid", "message", "timestamp")} for r in RECORDS]
    monkeypatch.setattr(archive, "_sdk", lambda verb, sid, *rest: bare)
    said = [m["content"] for m in archive.history(SID) if m["role"] == "assistant"]
    assert said == [TOLD, "Listo."]
    assert transcripts.told(paths.PROJECTS / "-home-u-demo" / f"{SID}.jsonl") == {"t1"}
