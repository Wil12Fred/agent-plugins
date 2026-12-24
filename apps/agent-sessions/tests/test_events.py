"""What changed in the sessions is heard as it happens: from the kernel, or by looking."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from agent_sessions import events, watching
from agent_sessions import settings as settings_mod
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="inotify is Linux's")


class Heard(FakeEngine):
    """An engine whose sessions are files in one folder: a line ``said`` in ``<sid>.log`` is a
    message, any other line is its own bookkeeping; the process of each is given."""

    def __init__(self, folder: Path, pids: dict[str, int] | None = None) -> None:
        super().__init__(sids=("s1", "s2"), rows=[{"sid": "s1", "status": "idle"}])
        self.folder, self.pids = folder, pids or {}

    def watch_paths(self) -> list[tuple[Path, int]]:
        return [(self.folder, 0)]

    def changes(self, path: Path, kind: str) -> list[tuple[str, str]]:
        if path.suffix != ".log" or kind == "deleted":
            return []
        last = path.read_text().splitlines()[-1:] if path.exists() else []
        return [(path.stem, "message")] if last == ["said"] else []

    def live_pids(self) -> dict[str, int]:
        return dict(self.pids)


def _sessions(engine: FakeEngine) -> Sessions:
    return Sessions(lambda: (engine,), settings_mod.load({}, {}))


def _until(follower: events.Follower, got: list[dict[str, Any]], seconds: float = 5) -> None:
    end = time.monotonic() + seconds
    while not got and time.monotonic() < end:
        follower.step(0.2)


@linux
def test_bookkeeping_is_no_news_and_what_was_said_is_one_event(tmp_path: Path) -> None:
    """Rule: only what was said makes an event, and the records of one turn make one. Measured on
    2026-12-24: Claude Code writes records of its own into a transcript hours after its last
    message; read as news, an idle session would rise to the top of the list. The control: a line
    said does make one, with the row the listing gives."""
    log = tmp_path / "s1.log"
    log.write_text("")
    got: list[dict[str, Any]] = []
    follower = events.Follower(_sessions(Heard(tmp_path)), got.append)
    try:
        assert follower.how == "inotify"
        with log.open("a") as out:
            out.write("bookkeeping\n")
        _until(follower, got, 1.5)
        assert got == []
        # Apart, so that the kernel tells each alone; within one gathering of changes.
        for _ in range(4):
            with log.open("a") as out:
                out.write("said\n")
            follower.step(0.04)
        _until(follower, got)
        time.sleep(events.DEBOUNCE * 2)
        follower.step(0.2)
    finally:
        follower.close()
    assert [(e["change"], e["sid"], e["row"]["status"]) for e in got] == [("message", "s1", "idle")]


@linux
def test_a_killed_process_is_heard_closed_from_the_kernel(tmp_path: Path) -> None:
    """Rule: the end of a session's process is heard from the kernel (``pidfd_open``), with no
    loop looking: one killed may leave its state file behind, so the files alone miss it."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    got: list[dict[str, Any]] = []
    follower = events.Follower(_sessions(Heard(tmp_path, {"s2": child.pid})), got.append)
    try:
        assert follower.polled == {} and len(follower.pidfds) == 1
        follower.step(0.3)
        assert got == []  # the control: running, it is no news
        child.kill()
        child.wait()
        _until(follower, got)
    finally:
        follower.close()
    assert [(e["change"], e["sid"]) for e in got] == [("closed", "s2")]


@linux
def test_a_state_file_written_by_renaming_is_heard(tmp_path: Path) -> None:
    """Rule: a file renamed into a watched folder is heard as made. A running session's state file
    is often written whole beside it and renamed over it, which only ``IN_MOVED_TO`` tells."""
    src = watching.Kernel([watching.Watched(tmp_path)])
    try:
        aside = tmp_path.parent / f"{tmp_path.name}-aside.json"
        aside.write_text("{}")
        os.rename(aside, tmp_path / "7.json")
        changes, _ = watching.wait(src, 2, [])
    finally:
        src.close()
    assert (tmp_path / "7.json", watching.CREATED) in changes


SCRIPT = [
    ("make", "a.log", "x\n"),
    ("append", "a.log", "y\n"),
    ("make", "b.log", ""),
    ("remove", "b.log", ""),
    ("rename", "c.tmp", "d.log"),
]


def _play(step: tuple[str, str, str], folder: Path) -> None:
    what, name, text = step
    path = folder / name
    if what == "make":
        path.write_text(text)
    elif what == "append":
        with path.open("a") as out:
            out.write(text)
    elif what == "remove":
        path.unlink()
    else:
        outside = folder.parent / f"{folder.name}-{name}"
        outside.write_text("z")
        os.rename(outside, folder / text)


def _heard(src: watching.Source, folder: Path) -> list[set[tuple[str, str]]]:
    seen: list[set[tuple[str, str]]] = []
    for step in SCRIPT:
        time.sleep(0.02)  # a looking loop tells a change by its time: in another moment
        _play(step, folder)
        changes, _ = watching.wait(src, 0.3, [])
        seen.append({(p.name, kind) for p, kind in changes})
    return seen


@linux
def test_looking_hears_what_the_kernel_hears(tmp_path: Path) -> None:
    """Rule: where inotify cannot be had (another system, no watches left), the looking loop says
    the same changes, so a listener cannot tell which one it has. Each step of the same script is
    compared, a file renamed in included; a file written in place twice within one look is one
    ``modified`` for both."""
    one, other = tmp_path / "kernel", tmp_path / "looking"
    one.mkdir()
    other.mkdir()
    kernel = watching.Kernel([watching.Watched(one)])
    looking = watching.Looking([watching.Watched(other)])
    try:
        by_kernel = _heard(kernel, one)
        by_looking = _heard(looking, other)
    finally:
        kernel.close()
    # The kernel tells a file made and written as made then written: both mean "it is new".
    made = watching.CREATED
    by_kernel = [s - {(n, watching.MODIFIED) for n, k in s if k == made} for s in by_kernel]
    assert by_looking == by_kernel
    assert by_looking[0] == {("a.log", watching.CREATED)}
    assert by_looking[4] == {("d.log", watching.CREATED)}


def test_without_inotify_the_loop_looks(tmp_path: Path) -> None:
    """Rule: a system without inotify is followed all the same, by the looking loop; it says so
    in the first event, ``resync``."""
    got: list[dict[str, Any]] = []
    follower = events.Follower(_sessions(Heard(tmp_path)), got.append, kernel=False)
    try:
        assert follower.how == "looking"
        time.sleep(0.02)
        (tmp_path / "s1.log").write_text("said\n")
        _until(follower, got)
    finally:
        follower.close()
    assert [(e["change"], e["sid"]) for e in got] == [("message", "s1")]
