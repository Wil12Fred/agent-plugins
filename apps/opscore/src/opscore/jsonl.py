"""A JSONL file read from either end, only the lines that hold a mark, so a reader stops where it
has its answer and never decodes what it would skip.

A transcript reaches hundreds of megabytes, and a listing wants a few of its lines. Read whole,
line by line, 192 of them took 2.3 s to list (measured 2026-12-26); here the file is read in
blocks and the marks are looked for in the bytes, so a line without one costs no Python at all.

A line is what Python's universal newlines makes one (``\\n``, ``\\r\\n`` or ``\\r`` ends it),
given as its bytes without its end, for the reader to decode: a multibyte character never holds a
newline byte, so decoding a line on its own gives what decoding the whole file in text mode does.
The last line is given even when no newline ends it yet, as text mode gives it: a reader that
parses it finds it partial while it is being written, and skips it as it would there.

A mark is looked for in the raw bytes, so it must be ASCII. A file that is valid UTF-8, as the
transcripts are, gives exactly the lines a search of the decoded text would; in bytes that are
not, a mark that only dropping an invalid byte would join is not found.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from io import BufferedIOBase

FIRST_BLOCK = 64 * 1024
LARGEST_BLOCK = 1024 * 1024


def _pattern(marks: Iterable[str]) -> re.Pattern[bytes]:
    words = [mark.encode("ascii") for mark in marks]
    if not words or not all(words):
        raise ValueError("a mark is a non-empty ASCII string, and at least one is given")
    return re.compile(b"|".join(re.escape(word) for word in words))


def _first_end(data: bytes | bytearray, lo: int, hi: int) -> int:
    """Where the first line in ``data[lo:hi]`` ends; ``-1``: it does not."""
    newline = data.find(b"\n", lo, hi)
    ret = data.find(b"\r", lo, hi if newline < 0 else newline)
    return newline if ret < 0 else ret


def _last_end(data: bytes | bytearray, lo: int, hi: int) -> int:
    """Where the last line ending in ``data[lo:hi]`` is; ``-1``: there is none."""
    newline = data.rfind(b"\n", lo, hi)
    ret = data.rfind(b"\r", max(lo, newline + 1), hi)
    return newline if ret < 0 else ret


def _marked(
    data: bytes | bytearray, lo: int, hi: int, base: int, pattern: re.Pattern[bytes]
) -> list[tuple[int, bytes]]:
    """The lines of ``data[lo:hi]`` holding a mark, first first, at ``base`` plus where they are
    in ``data``. ``lo`` starts a line and ``hi`` ends one.

    The marks are looked for in one pass, and nothing is copied but the lines found: a copy of
    each block cost as much as reading it, and a ``bytes.find`` for each mark read the block once
    per mark (measured 2026-12-26: six marks, 1.4 ms a megabyte; one pattern of them, 0.35)."""
    found: list[tuple[int, bytes]] = []
    pos = lo
    while hit := pattern.search(data, pos, hi):
        start = _last_end(data, pos, hit.start()) + 1 or pos
        end = _first_end(data, hit.end(), hi)
        end = hi if end < 0 else end
        found.append((base + start, bytes(data[start:end])))
        pos = end + 1
    return found


def forward(handle: BufferedIOBase, marks: Iterable[str]) -> Iterator[tuple[int, bytes]]:
    """``(offset, line)`` of each line holding one of ``marks``, from where ``handle`` is to the
    end, first first."""
    pattern = _pattern(marks)
    buffer = bytearray(LARGEST_BLOCK)  # one, read into again: a block allocated anew is paged in
    view = memoryview(buffer)
    base = handle.tell()
    begun, before = base, list[bytes]()  # a line begun in an earlier block, not ended yet
    size = FIRST_BLOCK
    while got := handle.readinto(view[:size]):
        size = min(size * 2, LARGEST_BLOCK)
        first = _first_end(buffer, 0, got)
        if first < 0:
            before.append(bytes(view[:got]))
            base += got
            continue
        line = b"".join([*before, view[:first]])
        yield from _marked(line, 0, len(line), begun, pattern)
        last = _last_end(buffer, first, got)
        yield from _marked(buffer, first + 1, last, base, pattern)
        begun, before = base + last + 1, [bytes(view[last + 1 : got])]
        base += got
    if line := b"".join(before):
        yield from _marked(line, 0, len(line), begun, pattern)


def backward(handle: BufferedIOBase, marks: Iterable[str]) -> Iterator[tuple[int, bytes]]:
    """``(offset, line)`` of each line holding one of ``marks`` in the whole file, last first,
    read back from its end in blocks."""
    pattern = _pattern(marks)
    buffer = bytearray(LARGEST_BLOCK)
    view = memoryview(buffer)
    pos = handle.seek(0, 2)
    size = FIRST_BLOCK
    after: list[bytes] = []  # a line that goes on before this block, its known part; newest last
    while pos > 0:
        start = max(0, pos - size)
        size = min(size * 2, LARGEST_BLOCK)
        handle.seek(start)
        got = handle.readinto(view[: pos - start])
        pos = start
        first = _first_end(buffer, 0, got) if start else -1
        if start and first < 0:
            after.append(bytes(view[:got]))
            continue
        last = _last_end(buffer, 0, got)
        line = b"".join([view[last + 1 : got], *reversed(after)])
        yield from _marked(line, 0, len(line), start + last + 1, pattern)
        if last > first:
            yield from reversed(_marked(buffer, first + 1, last, start, pattern))
        after = [bytes(view[:first])] if start else []
