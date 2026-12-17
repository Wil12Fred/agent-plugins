"""A session opened by hand is recognised by the process that holds its connection."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from agent_sessions import peer

linux = pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="needs Linux's /proc")
ROWS = [
    {"sid": "c-1", "engine": "claude", "pid": 10},
    {"sid": "x-open", "engine": "codex", "pid": 20},
    {"sid": "x-none", "engine": "codex", "pid": None},
]


@linux
def test_rule_the_process_that_connected_is_the_caller_and_not_its_parent() -> None:
    """Walking up the parents took a Codex started from a Claude session for that session."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as mine:
            found = peer.of(mine.getsockname(), port)
            assert found is not None and found.pid == os.getpid()
        child = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import socket,sys; s=socket.create_connection(('127.0.0.1',int(sys.argv[1])));"
                "print(s.getsockname()[1],flush=True); sys.stdin.read()",
                str(port),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert child.stdout is not None
        found = peer.of(("127.0.0.1", int(child.stdout.readline())), port)
        child.communicate("")
        assert found is not None and found.pid == child.pid != os.getpid()


@linux
def test_rule_another_machine_or_an_unknown_connection_is_nobody() -> None:
    assert peer.of(("192.0.2.7", 4000), 8000) is None
    assert peer.of(("not-an-address", 4000), 8000) is None
    assert peer.of(("127.0.0.1", 1), 2) is None
    assert peer.of(None, 8000) is None


def test_rule_a_process_is_the_session_it_has_open() -> None:
    found = peer.row_of(peer.Peer(10, "claude"), ROWS)
    assert found is not None and found["sid"] == "c-1"
    assert peer.row_of(peer.Peer(11, "claude"), ROWS) is None
    assert peer.row_of(None, ROWS) is None


def test_rule_a_thread_is_believed_only_from_its_own_program_and_process() -> None:
    """Any program can write a thread's id in a call: a shell's does not count."""
    found = peer.row_of(peer.Peer(99, "codex", "x-none"), ROWS)
    assert found is not None and found["sid"] == "x-none"
    assert peer.row_of(peer.Peer(99, "curl", "x-none"), ROWS) is None
    assert peer.row_of(peer.Peer(99, "codex", "x-open"), ROWS) is None  # open in another
    assert peer.row_of(peer.Peer(20, "codex", "x-open"), ROWS) is ROWS[1]
