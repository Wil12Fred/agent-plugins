"""A transcript read from its two ends says what one read whole says, field for field.

:func:`transcripts.scan_session` is what a listing reads; :func:`transcripts.parse_session`,
which reads every line, is the reference it is held to. Measured on 2026-12-26, on 234 real
transcripts (1 GB), the two agreed on every one, and the listing went from 2.3 s to 0.1 s.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore import jsonl

from codex_sessions import transcripts
from codex_sessions.transcripts import parse_session, scan_session

SID = "019ee964-0000-7000-8000-0000000000aa"
OTHER = "019ee964-0000-7000-8000-0000000000bb"


def meta(**extra: Any) -> tuple[str, dict[str, Any]]:
    return "session_meta", {"id": SID, "cwd": "/w/start", "timestamp": "t0", **extra}


def said(role: str, text: str) -> tuple[str, dict[str, Any]]:
    kind = "input_text" if role == "user" else "output_text"
    return "response_item", {
        "type": "message",
        "role": role,
        "content": [{"type": kind, "text": text}],
    }


def event(kind: str, **payload: Any) -> tuple[str, dict[str, Any]]:
    return "event_msg", {"type": kind, **payload}


def usage(tokens: int, window: int | None = 258400) -> tuple[str, dict[str, Any]]:
    info = {"last_token_usage": {"total_tokens": tokens}, "model_context_window": window}
    return event("token_count", info=info)


def context(cwd: str = "", model: str = "") -> tuple[str, dict[str, Any]]:
    return "turn_context", {"cwd": cwd, "model": model}


def work(n: int) -> list[tuple[str, dict[str, Any]]]:
    """What fills a transcript between what a listing wants: tool calls whose output quotes the
    marks (escaped, as a string holds them) and is long, and the agent's own notes."""
    output = json.dumps({"role": "assistant", "type": "turn_context", "x": "y" * 4000})
    filler = [("response_item", {"type": "function_call_output", "output": output})] * 3
    return [row for _ in range(n) for row in (*filler, said("assistant", "a note"))]


def write(path: Path, *rows: tuple[str, dict[str, Any]], end: str = "\n", tail: str = "") -> Path:
    lines = [
        json.dumps({"timestamp": "t", "type": kind, "payload": p}, separators=(",", ":"))
        for kind, p in rows
    ]
    path.write_text(end.join(lines) + end + tail, encoding="utf-8")
    return path


def both(path: Path) -> transcripts.CodexSession | None:
    """The scan's answer, after checking it is the whole read's."""
    whole, scanned = parse_session(path), scan_session(path)
    assert scanned == whole
    return scanned


def test_the_latest_state_only_at_the_end_of_a_long_transcript_is_read(tmp_path: Path) -> None:
    """Rule: the answer, the context, the folder and the model it last ran with are the last ones
    written, found reading back from the end past megabytes that do not say them. Control: the same
    transcript without that end gives what its middle said, so the end is what was read."""
    body = [
        meta(model="m-start"),
        said("user", "abre esto"),
        said("assistant", "temprano"),
        usage(10),
    ]
    body += work(150)  # more than the largest block read
    end = [
        context("/w/later", "m-later"),
        usage(900, 300000),
        event("task_complete", last_agent_message="final"),
    ]
    found = both(write(tmp_path / f"rollout-{SID}.jsonl", *body, *end))
    assert found is not None
    assert (found.last_response, found.context_tokens, found.context_window) == (
        "final",
        900,
        300000,
    )
    assert (found.cwd, found.model) == ("/w/later", "m-later")
    assert (tmp_path / f"rollout-{SID}.jsonl").stat().st_size > jsonl.LARGEST_BLOCK

    control = both(write(tmp_path / "control.jsonl", *body))
    assert control is not None
    assert (control.last_response, control.context_tokens) == ("a note", 10)
    assert (control.cwd, control.model) == ("/w/start", "m-start")


def test_reading_back_stops_where_the_state_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: what is before the latest state is not parsed: the reason for reading from the end
    (192 transcripts read whole took 2.3 s). Control: a transcript that never says its context
    is read through, as it must be to know that."""
    parsed: list[bytes] = []
    record = transcripts._record
    monkeypatch.setattr(transcripts, "_record", lambda line: parsed.append(line) or record(line))
    body = [meta(model="m"), said("user", "abre esto"), *work(200)]
    write(tmp_path / "a.jsonl", *body, context("/w", "m"), usage(5), said("assistant", "fin"))
    assert scan_session(tmp_path / "a.jsonl") is not None
    assert len(parsed) < 10

    parsed.clear()
    write(tmp_path / "b.jsonl", *body, said("assistant", "fin"))
    assert both(tmp_path / "b.jsonl") is not None
    assert len(parsed) > 200


def test_a_title_said_only_in_the_head_is_found(tmp_path: Path) -> None:
    """Rule: the title is the first prompt a person wrote, after what Codex injects, though the
    rest of a long transcript never says another. Control: a later prompt does not take its
    place, and where the only prompt is at the very end, that one is the title."""
    injected = said("user", "<environment_context>x</environment_context>")
    head = [
        meta(),
        injected,
        event("user_message", message="# AGENTS.md instructions"),
        said("user", "revisa el login"),
    ]
    found = both(write(tmp_path / "a.jsonl", *head, *work(100), said("assistant", "hecho")))
    assert found is not None and found.first_user == "revisa el login"

    later = both(write(tmp_path / "b.jsonl", *head, *work(100), said("user", "otra cosa")))
    assert later is not None and later.first_user == "revisa el login"
    last = both(
        write(
            tmp_path / "c.jsonl",
            meta(),
            injected,
            *work(100),
            event("user_message", message="al final"),
        )
    )
    assert last is not None and last.first_user == "al final"


def test_a_partial_last_line_is_skipped_as_a_whole_read_skips_it(tmp_path: Path) -> None:
    """Rule: a line still being written does not parse, and the state before it stands. Control:
    once written whole, that line is the state."""
    rows = [
        meta(),
        said("user", "hola"),
        *work(20),
        event("task_complete", last_agent_message="antes"),
    ]
    partial = '{"timestamp":"t","type":"event_msg",'
    partial += '"payload":{"type":"task_complete","last_agent_message":"desp'
    found = both(write(tmp_path / "a.jsonl", *rows, tail=partial))
    assert found is not None and found.last_response == "antes"
    whole = both(write(tmp_path / "b.jsonl", *rows, tail=partial + 'ués"}}\n'))
    assert whole is not None and whole.last_response == "después"


CASES: dict[str, tuple[tuple[str, dict[str, Any]], ...]] = {
    "a subagent's, holding its parent's description after its own": (
        meta(parent_thread_id=OTHER),
        ("session_meta", {"id": OTHER, "cwd": "/w/parent", "model": "m-parent"}),
        said("user", "tarea"),
        said("assistant", "hecha"),
    ),
    "a turn context before the description": (
        context("/w/before", "m-before"),
        meta(cwd="", model=""),
    ),
    "a description that names no folder, after a context that does": (
        context("/w/before"),
        meta(cwd=""),
        usage(3),
    ),
    "the model only in the description's git": (meta(git={"model": "m-git"}),),
    "the model in a context before a description with a git model": (
        context(model="m-ctx"),
        meta(git={"model": "m-git"}),
    ),
    "a context and a window said apart": (
        meta(),
        usage(7, None),
        usage(0, 1000),
        event("token_count", info=None),
    ),
    "empty answers do not replace one": (
        meta(),
        event("agent_message", message="dicho"),
        event("task_complete", last_agent_message=""),
        said("assistant", ""),
        event("agent_message", message=""),
    ),
    "a compacted history that quotes every kind": (
        meta(),
        said("user", "primero"),
        (
            "compacted",
            {
                "message": "",
                "replacement_history": [said("user", "x")[1], said("assistant", "y")[1]],
            },
        ),
        context("/w/c", "m-c"),
    ),
    "no description: the id from the name": (said("user", "hola"), said("assistant", "sí")),
    "nothing at all": (),
}


@pytest.mark.parametrize("case", CASES, ids=list(CASES))
@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_every_shape_reads_as_a_whole_read_reads_it(tmp_path: Path, case: str, end: str) -> None:
    """Rule: field for field, whatever order the records come in and however lines end. Control:
    the cases differ from each other, so a scan that answered one fixed session would fail."""
    both(write(tmp_path / f"rollout-{SID}.jsonl", *CASES[case], end=end))
    both(write(tmp_path / "unnamed.jsonl", *CASES[case], end=end))
    answers = {
        repr(parse_session(write(tmp_path / f"{n}-{SID}.jsonl", *rows)))
        for n, rows in enumerate(CASES.values())
    }
    assert len(answers) > len(CASES) // 2


def test_a_transcript_that_cannot_be_read_is_none(tmp_path: Path) -> None:
    """Rule: as for a whole read, an unreadable one is not a session. Control: a readable one is."""
    assert scan_session(tmp_path / f"rollout-{SID}.jsonl") is None
    assert scan_session(write(tmp_path / f"rollout-{SID}.jsonl", meta())) is not None
