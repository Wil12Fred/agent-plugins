"""Spare ports and scratch dirs."""

from __future__ import annotations

import socket
import subprocess
from pathlib import Path

import pytest
from conftest import PORT_LOW

from warden import ports, runtime
from warden.config import Ports

SPAN = Ports(PORT_LOW, PORT_LOW + 4)


def test_a_port_is_never_handed_out_twice(runtime_dir: Path) -> None:
    """Rule: two sessions asking get different ports, while both holders live."""
    root = runtime.root()
    pid = runtime.me()["pid"]
    first = ports.lease(root, SPAN, who="a", pid=pid, count=2, now=0, free=lambda p: True)
    second = ports.lease(root, SPAN, who="b", pid=pid, count=2, now=0, free=lambda p: True)
    assert not set(first) & set(second)
    with pytest.raises(ports.NoPortError):
        ports.lease(root, SPAN, who="c", pid=pid, count=2, now=0, free=lambda p: True)


def test_a_port_comes_back_when_its_holder_dies(runtime_dir: Path) -> None:
    """Rule: a port held for a process is free again once that process is gone."""
    root = runtime.root()
    holder = subprocess.Popen(["sleep", "60"])
    try:
        taken = ports.lease(
            root, SPAN, who="a", pid=holder.pid, count=5, now=0, free=lambda p: True
        )
        assert len(taken) == 5
    finally:
        holder.kill()
        holder.wait()
    again = ports.lease(
        root, SPAN, who="b", pid=runtime.me()["pid"], count=5, now=0, free=lambda p: True
    )
    assert again == taken


def test_release_gives_a_port_back(runtime_dir: Path) -> None:
    """Rule: `warden release` frees a port before its holder exits; one not held is said."""
    root = runtime.root()
    pid = runtime.me()["pid"]
    taken = ports.lease(root, SPAN, who="a", pid=pid, count=5, now=0, free=lambda p: True)
    assert ports.release(root, [taken[0], 1]) == [taken[0]]
    assert ports.lease(root, SPAN, who="b", pid=pid, now=0, free=lambda p: True) == [taken[0]]


def test_a_port_already_bound_is_skipped(runtime_dir: Path) -> None:
    """Rule: a port something else listens on is not handed out; the next one is (control)."""
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", PORT_LOW))
        busy.listen()
        assert not ports.bindable(PORT_LOW)
        found = ports.lease(runtime.root(), SPAN, who="a", pid=runtime.me()["pid"], now=0)
    assert found == [PORT_LOW + 1]


def test_a_dead_pid_cannot_hold_ports(runtime_dir: Path) -> None:
    """Rule: a holder that does not exist is refused, or its ports would come back at once."""
    with pytest.raises(Exception, match="no such process"):
        ports.lease(runtime.root(), SPAN, who="a", pid=2**22 + 7, now=0)


def test_scratch_is_private_and_kept(runtime_dir: Path) -> None:
    """Rule: a scratch dir is under the runtime dir, mode 0700, and asking again returns it."""
    root = runtime.root()
    found, made = ports.scratch(root, "quill-test", who="a", now=0)
    assert made and found.parent == root / "scratch" and found.stat().st_mode & 0o777 == 0o700
    assert ports.scratch(root, "quill-test", who="b", now=1) == (found, False)
    assert ports.scratches(root)[0]["who"] == "a"
    with pytest.raises(Exception, match="not a scratch name"):
        ports.scratch(root, "../up", who="a", now=0)
