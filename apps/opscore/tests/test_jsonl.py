"""A file read from either end gives the lines a whole read would, wherever the blocks fall."""

from __future__ import annotations

import io
import random
from typing import Any

import pytest

from opscore import jsonl

MARKS = ('"want"', '"also"')


def whole(data: bytes, marks: tuple[str, ...] = MARKS) -> list[tuple[int, bytes]]:
    """What text mode reads, as ``(offset, line)``, of the lines holding a mark: the reference."""
    found, at = [], 0
    # latin-1 keeps a byte a character, so offsets are counted in the text; newline="" splits as
    # universal newlines do and leaves each end as it was
    for line in io.TextIOWrapper(io.BytesIO(data), encoding="latin-1", newline=""):
        raw = line.rstrip("\r\n").encode("latin-1")
        if any(mark.encode() in raw for mark in marks):
            found.append((at, raw))
        at += len(line)
    return found


class Counted(io.BytesIO):
    """A file that counts what is read of it."""

    read_bytes = 0

    def readinto(self, buffer: Any) -> int:
        got = super().readinto(buffer)
        self.read_bytes += got
        return got


def corpus(seed: int) -> bytes:
    rng = random.Random(seed)
    words = ['"want"', '"also"', '"other"', "x" * 40, "y" * 3000, "é", ","]
    lines = ["".join(rng.choice(words) for _ in range(rng.randint(0, 12))) for _ in range(300)]
    ends = [rng.choice(["\n", "\n", "\n", "\r\n", "\r"]) for _ in lines]
    text = "".join(line + end for line, end in zip(lines, ends, strict=True))
    body = text.encode("utf-8")
    return (
        b'"other"\n' + body[: rng.randint(len(body) // 2, len(body))]
    )  # often a partial last line


@pytest.fixture(params=[(7, 16), (64, 1024), (jsonl.FIRST_BLOCK, jsonl.LARGEST_BLOCK)])
def blocks(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Small blocks put a line across many of them, and an end of line on a block's edge."""
    first, largest = request.param
    monkeypatch.setattr(jsonl, "FIRST_BLOCK", first)
    monkeypatch.setattr(jsonl, "LARGEST_BLOCK", largest)


@pytest.mark.usefixtures("blocks")
@pytest.mark.parametrize("seed", range(12))
def test_either_end_gives_what_a_whole_read_gives(seed: int) -> None:
    """Rule: forward gives the marked lines a text-mode read gives, first first, and backward the
    same last first, each at the offset where it starts; ``\\r\\n`` and ``\\r`` end a line as
    universal newlines do, and a last line with no end is given too. Control: a line without a
    mark is not given (the corpus holds many), so a reader that gave every line fails here."""
    data = corpus(seed)
    expected = whole(data)
    assert list(jsonl.forward(io.BytesIO(data), MARKS)) == expected
    assert list(jsonl.backward(io.BytesIO(data), MARKS)) == expected[::-1]
    assert all(data[at : at + len(line)] == line for at, line in expected)
    assert len(expected) < len(whole(data, (*MARKS, '"other"')))


@pytest.mark.usefixtures("blocks")
def test_a_line_longer_than_any_block_is_one_line() -> None:
    """Rule: a line is gathered whole however many blocks it spans, read from either end.
    Control: the short lines around it are still their own."""
    data = b'{"want": 1}\n{"also": "' + b"z" * 50_000 + b'"}\n{"want": 3}'
    lines = [line for _, line in jsonl.backward(io.BytesIO(data), MARKS)]
    assert lines == [b'{"want": 3}', b'{"also": "' + b"z" * 50_000 + b'"}', b'{"want": 1}']
    assert [line for _, line in jsonl.forward(io.BytesIO(data), MARKS)] == lines[::-1]


def test_a_reader_that_stops_reads_no_further() -> None:
    """Rule: backward reads from the end only as far as it is asked to: the point of it. Control:
    asked for everything, it reads the whole file."""
    data = b'{"want": 0}\n' + b"filler\n" * 1_000_000 + b'{"want": 1}\n'
    handle = Counted(data)
    assert next(jsonl.backward(handle, MARKS))[1] == b'{"want": 1}'
    assert handle.read_bytes == jsonl.FIRST_BLOCK
    every = list(jsonl.backward(handle, MARKS))
    assert [line for _, line in every] == [b'{"want": 1}', b'{"want": 0}']
    assert handle.read_bytes == jsonl.FIRST_BLOCK + len(data)


@pytest.mark.parametrize("marks", [(), ("",), ("é",)])
def test_a_mark_is_non_empty_ascii(marks: tuple[str, ...]) -> None:
    """Rule: marks are looked for in the bytes, so one that is not ASCII, or empty (it would
    match every line), is refused. Control: the ASCII marks above are taken."""
    with pytest.raises((ValueError, UnicodeEncodeError)):
        list(jsonl.forward(io.BytesIO(b"x\n"), marks))
