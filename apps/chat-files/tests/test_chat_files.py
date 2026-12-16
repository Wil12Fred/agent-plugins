"""Keeping a file that somebody on the network sent, and saying it to a model."""

from __future__ import annotations

import io
import os
import stat
import time
from pathlib import Path

import pytest

import chat_files
from chat_files import Files, Refused


def keep(files: Files, name: str, body: bytes, kind: str = "text/plain") -> chat_files.Kept:
    return files.keep(io.BytesIO(body), len(body), name, kind)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("../../etc/passwd", "passwd"),
        ("-rf.txt", "rf.txt"),
        ("a b;c.txt", "a_b_c.txt"),
        (".hidden", "hidden"),
        ("", "file"),
        ("notes.md", "notes.md"),
    ],
)
def test_a_name_is_never_a_path_nor_an_option(given: str, kept: str) -> None:
    """Rule: what a phone calls a file cannot choose where it lies. Control: a plain one stays."""
    assert chat_files.safe_name(given) == kept


def test_a_file_lies_in_its_own_folder_for_its_owner_alone(tmp_path: Path) -> None:
    one = keep(Files(tmp_path), "../x.txt", b"hello")
    path = Path(one.path)
    assert path.parent == tmp_path / one.id and path.read_bytes() == b"hello"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "path" not in one.shown()


def test_one_cut_short_is_not_kept(tmp_path: Path) -> None:
    with pytest.raises(Refused, match="stopped arriving"):
        Files(tmp_path).keep(io.BytesIO(b"half"), 9, "a.txt", "text/plain")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("key", ["../x", "0" * 15, "0" * 16, ""])
def test_an_id_that_is_none_finds_nothing(tmp_path: Path, key: str) -> None:
    """Rule: an id cannot leave the folder. Control: the one given back is found, and once."""
    files = Files(tmp_path)
    one = keep(files, "a.txt", b"x")
    assert files.of([one.id]) == [one]
    with pytest.raises(Refused, match="attach it again"):
        files.of([key])
    files.drop(one.id)
    with pytest.raises(Refused):
        files.of([one.id])


def test_an_old_one_goes_and_what_is_not_ours_stays(tmp_path: Path) -> None:
    files = Files(tmp_path)
    old, theirs = keep(files, "a.txt", b"x"), tmp_path / "theirs"
    theirs.mkdir()
    (theirs / ".about.json").write_text("{}")
    then = time.time() - chat_files.KEEP_SECONDS - 60
    for about in tmp_path.glob("*/.about.json"):
        os.utime(about, (then, then))
    files.sweep()
    assert not (tmp_path / old.id).exists() and theirs.exists()


def test_a_chat_is_given_the_words_and_a_session_the_path(tmp_path: Path) -> None:
    """Rule: a model that opens no file gets a text's words and a picture's ``@``; one that does
    gets where it lies. What is no text is refused to the first."""
    files = Files(tmp_path)
    text, picture = keep(files, "a.md", b"a red cart"), keep(files, "p.png", b"\0png", "image/png")
    said = chat_files.for_chat("and this?", [text, picture])
    assert said.startswith("and this?") and "a red cart" in said and f"@{picture.path}" in said
    assert chat_files.needs_sight([picture]) and not chat_files.needs_sight([text])
    assert text.path in chat_files.for_session("", [text])
    with pytest.raises(Refused, match="cannot open"):
        chat_files.for_chat("", [keep(files, "a.zip", b"PK\0\1", "application/zip")])


def test_a_recording_without_a_transcriber_says_so(tmp_path: Path) -> None:
    """Rule: the person is told why no words came. Control: with one, the words are there."""
    assert "no transcriber" in keep(Files(tmp_path), "v.m4a", b"s", "audio/mp4").note
    heard = keep(Files(tmp_path, ("echo", "hello")), "v.m4a", b"s", "audio/mp4")
    assert heard.said.startswith("hello") and heard.note == ""
