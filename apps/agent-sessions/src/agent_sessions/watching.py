"""Hearing that a file changed: from the kernel where it can tell (inotify), else by looking.

Nothing here knows whose files they are: an engine says which folders to watch and what a change
in one of them means. Nothing is kept: what was seen lives as long as the process that watches.
"""

from __future__ import annotations

import ctypes
import errno
import os
import select
import struct
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

IN_MODIFY = 0x00000002
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_Q_OVERFLOW = 0x00004000
IN_IGNORED = 0x00008000
IN_ISDIR = 0x40000000
IN_NONBLOCK = 0o4000
IN_CLOEXEC = 0o2000000
MASK = IN_MODIFY | IN_CLOSE_WRITE | IN_CREATE | IN_DELETE | IN_MOVED_TO | IN_MOVED_FROM
"""A file written in place, written and closed, made, removed, or renamed in or out: a state file
is often written by renaming a new one over it, which only ``IN_MOVED_TO`` tells."""
HEADER = struct.Struct("iIII")
"""``struct inotify_event``: wd, mask, cookie, len; then ``len`` bytes of name."""

CREATED, MODIFIED, DELETED, OVERFLOW = "created", "modified", "deleted", "overflow"


@dataclass(frozen=True)
class Watched:
    """A folder to hear, and how many levels of folders under it too (``0``: itself only). A
    folder made later under it, within ``depth``, is heard from then on."""

    path: Path
    depth: int = 0


Change = tuple[Path, str]
"""A path and what happened to it: ``created``, ``modified``, ``deleted``; or ``overflow`` (with
the folder), when the kernel dropped some and anything may have changed."""


def _folders(spec: Watched) -> Iterable[tuple[Path, int]]:
    """``spec`` and the folders under it, each with how many levels further down are watched."""
    if not spec.path.is_dir():
        return
    stack = [(spec.path, spec.depth)]
    while stack:
        folder, left = stack.pop()
        yield folder, left
        if left <= 0:
            continue
        try:
            stack += [(p, left - 1) for p in folder.iterdir() if p.is_dir()]
        except OSError:
            continue


class Kernel:
    """inotify through libc: Linux only; ``OSError`` when it cannot be had, and the caller looks
    instead. ``ENOSPC`` from a watch means the user's limit of watches is reached."""

    how = "inotify"

    def __init__(self, specs: list[Watched]) -> None:
        if not sys.platform.startswith("linux"):
            raise OSError(errno.ENOSYS, "inotify is Linux's")
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = int(self.libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC))
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        self.dirs: dict[int, tuple[Path, int]] = {}
        try:
            for spec in specs:
                for folder, left in _folders(spec):
                    self._add(folder, left)
        except OSError:
            os.close(self.fd)
            raise

    def _add(self, folder: Path, left: int) -> None:
        wd = int(self.libc.inotify_add_watch(self.fd, os.fsencode(folder), MASK))
        if wd < 0:
            code = ctypes.get_errno()
            if code in (errno.ENOENT, errno.ENOTDIR, errno.EACCES):
                return  # gone or not ours to read: nothing to hear there
            raise OSError(code, f"inotify_add_watch {folder}: {os.strerror(code)}")
        self.dirs[wd] = (folder, left)

    def fileno(self) -> int:
        return self.fd

    def read(self) -> list[Change]:
        try:
            data = os.read(self.fd, 1 << 16)
        except BlockingIOError:
            return []
        found: list[Change] = []
        at = 0
        while at + HEADER.size <= len(data):
            wd, mask, _cookie, size = HEADER.unpack_from(data, at)
            raw = data[at + HEADER.size : at + HEADER.size + size].rstrip(b"\0")
            at += HEADER.size + size
            if mask & IN_Q_OVERFLOW:
                found.append((Path("/"), OVERFLOW))
                continue
            if mask & IN_IGNORED:
                self.dirs.pop(wd, None)
                continue
            folder, left = self.dirs.get(wd, (None, 0))
            if folder is None or not raw:
                continue
            path = folder / os.fsdecode(raw)
            if mask & IN_ISDIR:
                if mask & (IN_CREATE | IN_MOVED_TO) and left > 0:
                    # Made after the watch began: heard from now on, and what is in it already
                    # was made in the moment between.
                    for sub, sub_left in _folders(Watched(path, left - 1)):
                        self._add(sub, sub_left)
                        found += [(f, CREATED) for f in _files(sub)]
                continue
            if mask & (IN_CREATE | IN_MOVED_TO):
                found.append((path, CREATED))
            elif mask & (IN_DELETE | IN_MOVED_FROM):
                found.append((path, DELETED))
            else:
                found.append((path, MODIFIED))
        return found

    def close(self) -> None:
        os.close(self.fd)


def _files(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.is_file()]
    except OSError:
        return []


@dataclass
class Looking:
    """The same changes, found by comparing what the folders hold from one look to the next:
    where inotify cannot be had. It is a loop in the watching process, not a timer of the system."""

    specs: list[Watched]
    seen: dict[Path, tuple[int, int]] = field(default_factory=dict)
    how = "looking"

    def __post_init__(self) -> None:
        self.seen = self._scan()

    def _scan(self) -> dict[Path, tuple[int, int]]:
        found: dict[Path, tuple[int, int]] = {}
        for spec in self.specs:
            for folder, _left in _folders(spec):
                for path in _files(folder):
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    found[path] = (st.st_mtime_ns, st.st_size)
        return found

    def fileno(self) -> int | None:
        return None

    def read(self) -> list[Change]:
        now = self._scan()
        found: list[Change] = [(p, CREATED) for p in now if p not in self.seen]
        found += [(p, MODIFIED) for p, was in self.seen.items() if p in now and now[p] != was]
        found += [(p, DELETED) for p in self.seen if p not in now]
        self.seen = now
        return found

    def close(self) -> None:
        return None


Source = Kernel | Looking


def source(specs: list[Watched], *, kernel: bool = True) -> Source:
    """inotify when it can be had and ``kernel``; else the looking loop."""
    if kernel:
        try:
            return Kernel(specs)
        except OSError:
            pass
    return Looking(specs)


def wait(src: Source, timeout: float, fds: Iterable[int]) -> tuple[list[Change], list[int]]:
    """What changed, and which of ``fds`` (process fds) became readable, within ``timeout``."""
    own = src.fileno()
    watched = [*fds, *([own] if own is not None else [])]
    if watched:
        ready, _, _ = select.select(watched, [], [], max(0.0, timeout))
    else:
        select.select([], [], [], max(0.0, timeout))
        ready = []
    changes = src.read() if own is None or own in ready else []
    return changes, [fd for fd in ready if fd != own]
