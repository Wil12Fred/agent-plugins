"""A session's title is its last ``ai-title`` record, read back from the end of its transcript.

Read whole, the transcripts of one listing took half a second for their titles (measured on
2026-12-26, 110 of them); the last record is the one that counts, and the end is where it is.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from claude_sessions import transcripts
from claude_sessions.transcripts import ai_title


def whole(path: Path) -> str | None:
    """The title as reading every line finds it: the reference the reading back is held to."""
    title = None
    for line in path.open(encoding="utf-8", errors="ignore"):
        if '"ai-title"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("type") == "ai-title" and record.get("aiTitle"):
            title = str(record["aiTitle"])
    return title


def titled(text: str) -> dict[str, Any]:
    return {"type": "ai-title", "aiTitle": text, "sessionId": "s"}


def work(n: int) -> list[dict[str, Any]]:
    """What fills a transcript: messages, one quoting the record's name in its text."""
    said = {"type": "assistant", "message": {"content": [{"type": "text", "text": "x" * 3000}]}}
    quoted = {"type": "user", "message": {"content": '{"type": "ai-title", "aiTitle": "falso"}'}}
    return [said] * n + [quoted]


def write(path: Path, *records: dict[str, Any], tail: str = "") -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in records) + tail, encoding="utf-8")
    return path


def test_a_title_only_in_the_head_of_a_long_transcript_is_found(tmp_path: Path) -> None:
    """Rule: reading back goes as far as it must: a title written once, at the start, before
    megabytes of conversation, is the title. Control: one that never had a title has none."""
    path = write(tmp_path / "a.jsonl", {"type": "user"}, titled("Arreglar el login"), *work(700))
    assert path.stat().st_size > 2_000_000
    assert ai_title(path) == whole(path) == "Arreglar el login"
    untitled = write(tmp_path / "b.jsonl", {"type": "user"}, *work(700))
    assert ai_title(untitled) is whole(untitled) is None


def test_the_last_title_is_the_title(tmp_path: Path) -> None:
    """Rule: Claude Code titles a session again as it goes, and the newest one counts; an empty
    one does not. Control: the first title, alone, is the title."""
    path = write(tmp_path / "a.jsonl", titled("primero"), *work(50), titled("segundo"), titled(""))
    assert ai_title(path) == whole(path) == "segundo"
    assert ai_title(write(tmp_path / "b.jsonl", titled("primero"), *work(50))) == "primero"


def test_a_partial_last_line_is_skipped(tmp_path: Path) -> None:
    """Rule: a title still being written does not parse, and the one before it stands. Control:
    written whole, it is the title."""
    partial = '{"type": "ai-title", "aiTitle": "nuev'
    path = write(tmp_path / "a.jsonl", titled("viejo"), *work(5), tail=partial)
    assert ai_title(path) == whole(path) == "viejo"
    path = write(tmp_path / "b.jsonl", titled("viejo"), *work(5), tail=partial + 'o"}\r\n')
    assert ai_title(path) == whole(path) == "nuevo"


def test_no_transcript_no_title(tmp_path: Path) -> None:
    """Rule: a missing transcript has no title, rather than an error. Control: a written one
    does."""
    assert ai_title(tmp_path / "missing.jsonl") is None
    assert ai_title(write(tmp_path / "a.jsonl", titled("t"))) == "t"


@pytest.mark.parametrize("cut", [1, 17, 4096])
def test_every_title_reads_the_same_wherever_blocks_fall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: int
) -> None:
    """Rule: the answer does not depend on how the file is cut into blocks. Control: the title
    found is the one written last, not any other in the file."""
    from opscore import jsonl

    monkeypatch.setattr(jsonl, "FIRST_BLOCK", cut)
    path = write(tmp_path / "a.jsonl", titled("uno"), *work(3), titled("dos"), *work(2))
    assert ai_title(path) == whole(path) == "dos"
    assert transcripts.ai_title(path) != "uno"
