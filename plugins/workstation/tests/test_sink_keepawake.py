"""Tests for the screen keep-awake helper shipped with the PipeWire audio skill.

The script is a standalone file (a skill's `scripts/` travels by copy), so it is
loaded by path rather than imported from a package.
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/linux-pipewire-audio-ops/scripts/sink_keepawake.py"
)


def _load() -> ModuleType:
    """Compile the source on every run, for the reason given in test_webapp_launch."""
    import importlib.util

    spec = importlib.util.spec_from_loader("sink_keepawake", loader=None, origin=str(SCRIPT))
    assert spec
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(SCRIPT)
    sys.modules["sink_keepawake"] = module
    exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), module.__dict__)
    return module


ka: Any = _load()

SINK = "alsa_output.example.playback.3.0"
LISTING = (
    "41\talsa_output.example.playback.0.0\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
    f"42\t{SINK}\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n"
    f"43\t{SINK}.extra\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n"
)


# ── configuration ────────────────────────────────────────────────────────────


def test_unset_sink_refuses_and_names_the_variable() -> None:
    """Rule: no default sink. An unset sink must refuse, naming KEEPAWAKE_SINK,
    rather than watch nothing and report that nothing is playing."""
    with pytest.raises(ka.ConfigError, match="KEEPAWAKE_SINK"):
        ka.read_config({})
    with pytest.raises(ka.ConfigError, match="KEEPAWAKE_SINK"):
        ka.read_config({"KEEPAWAKE_SINK": "  "})


def test_set_sink_is_accepted_with_defaults() -> None:
    """Control: a configured sink starts, with 5 s poll and 5 s minimum playback."""
    assert ka.read_config({"KEEPAWAKE_SINK": SINK}) == (SINK, 5.0, 5.0)


def test_bad_numbers_refuse() -> None:
    """Rule: a malformed interval is an error naming its variable, not a silent default."""
    with pytest.raises(ka.ConfigError, match="KEEPAWAKE_INTERVAL"):
        ka.read_config({"KEEPAWAKE_SINK": SINK, "KEEPAWAKE_INTERVAL": "soon"})
    with pytest.raises(ka.ConfigError, match="KEEPAWAKE_INTERVAL"):
        ka.read_config({"KEEPAWAKE_SINK": SINK, "KEEPAWAKE_INTERVAL": "0"})
    assert ka.read_config({"KEEPAWAKE_SINK": SINK, "KEEPAWAKE_MIN_SECONDS": "0"})[2] == 0.0


# ── sink state ───────────────────────────────────────────────────────────────


def test_state_is_read_for_the_exact_sink_only() -> None:
    """Rule: the name must match exactly. A prefix match would read a sibling sink
    (here `.extra`, IDLE) and the screen would follow the wrong output."""
    assert ka.parse_sink_state(LISTING, SINK) == "RUNNING"
    assert ka.parse_sink_state(LISTING, SINK + ".extra") == "IDLE"


def test_absent_sink_reads_as_none() -> None:
    """Control: a sink that is not listed (unplugged monitor) is None, never RUNNING."""
    assert ka.parse_sink_state(LISTING, "alsa_output.example.missing") is None
    assert ka.parse_sink_state("", SINK) is None


def test_decider_waits_for_continuous_playback() -> None:
    """Rule: inhibit only after `min_seconds` of uninterrupted RUNNING, so a
    notification sound does not hold the screen on; any other state resets."""
    d = ka.Decider(5.0)
    assert d.update("RUNNING", 100.0) is False
    assert d.update("RUNNING", 104.0) is False
    assert d.update("RUNNING", 105.0) is True
    assert d.update("IDLE", 106.0) is False
    assert d.update("RUNNING", 107.0) is False  # restarted, not resumed


def test_decider_never_holds_for_other_states() -> None:
    """Control: SUSPENDED, IDLE and absent never hold, however long they last."""
    d = ka.Decider(0.0)
    for t, state in enumerate(["SUSPENDED", "IDLE", None, "SUSPENDED"]):
        assert d.update(state, float(t * 100)) is False
    assert d.update("RUNNING", 500.0) is True


# ── D-Bus wire format ────────────────────────────────────────────────────────


def test_call_round_trips_through_the_parser() -> None:
    """Rule: the marshaller and the parser agree on padding. A misaligned header
    field is rejected by the bus and the call never reaches PowerDevil."""
    body = ka.marshal_body("uss", (4, "app", "why"))
    msg = ka.marshal_call(7, "dest.x", "/a/b", "iface.y", "Member", "uss", body)
    assert ka.message_length(msg[:16]) == len(msg)
    mtype, fields, parsed_body = ka.parse_header(msg)
    assert mtype == 1
    assert fields == {1: "/a/b", 2: "iface.y", 3: "Member", 6: "dest.x", 8: "uss"}
    assert parsed_body == body
    assert struct.unpack_from("<I", parsed_body, 0) == (4,)


def test_body_rejects_unsupported_types() -> None:
    """Control: anything beyond `u`/`s` raises instead of being sent malformed."""
    with pytest.raises(ValueError):
        ka.marshal_body("x", (1,))
    with pytest.raises(ValueError):
        ka.marshal_body("u", ("not an int",))


def test_bus_path_comes_from_the_address_or_runtime_dir() -> None:
    """Rule: the session bus is found from the environment, and refused without one."""
    assert (
        ka.session_bus_path({"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/x/bus,guid=1"})
        == "/run/x/bus"
    )
    assert ka.session_bus_path({"XDG_RUNTIME_DIR": "/run/y"}) == "/run/y/bus"
    with pytest.raises(ka.ConfigError):
        ka.session_bus_path({})


# ── against a fake bus ───────────────────────────────────────────────────────


def _reply(reply_serial: int, mtype: int = 2, error: str = "", text: str | None = None) -> bytes:
    """A minimal reply: REPLY_SERIAL, ERROR_NAME for errors, and an optional `s` body."""
    arr = bytearray()
    arr += bytes([5, 1]) + b"u\0" + struct.pack("<I", reply_serial)
    if error:
        arr += b"\0" * (-len(arr) % 8)
        e = error.encode()
        arr += bytes([4, 1]) + b"s\0" + struct.pack("<I", len(e)) + e + b"\0"
    body = b""
    if text is not None:
        arr += b"\0" * (-len(arr) % 8)
        arr += bytes([8, 1]) + b"g\0" + b"\x01s\0"
        body = struct.pack("<I", len(text.encode())) + text.encode() + b"\0"
    msg = struct.pack("<BBBBIII", ord("l"), mtype, 0, 1, len(body), 99, len(arr)) + arr
    return msg + b"\0" * (-len(msg) % 8) + body


class FakeBus:
    """Answers AUTH, Hello and AddInhibition; records each call's member and body."""

    def __init__(self, path: str, fail_member: str = "") -> None:
        self.calls: list[tuple[str, bytes]] = []
        self.owner = ":1.10"  # PowerDevil's unique name; a test changes it to fake a restart
        self.owner_body_missing = False  # reply to GetNameOwner without its string
        self.closed = threading.Event()
        self.fail_member = fail_member
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        conn, _ = self.server.accept()
        with conn:
            # one byte at a time: the client sends BEGIN and its first message
            # back to back, and a bigger read would swallow part of the message
            buf = b""
            while not buf.endswith(b"\r\n"):
                buf += conn.recv(1)
            conn.sendall(b"OK 0123456789abcdef\r\n")
            while not buf.endswith(b"BEGIN\r\n"):
                buf += conn.recv(1)
            while True:
                head = conn.recv(16, socket.MSG_WAITALL)
                if len(head) < 16:
                    self.closed.set()
                    return
                rest = conn.recv(ka.message_length(head) - 16, socket.MSG_WAITALL)
                _, fields, body = ka.parse_header(head + rest)
                serial = struct.unpack_from("<I", head, 8)[0]
                member = str(fields[3])
                self.calls.append((member, body))
                if member == self.fail_member:
                    conn.sendall(_reply(serial, 3, "org.example.Error.Denied"))
                elif member == "GetNameOwner" and self.owner_body_missing:
                    conn.sendall(_reply(serial))
                elif member == "GetNameOwner":
                    conn.sendall(_reply(serial, text=self.owner))
                else:
                    conn.sendall(_reply(serial + 1000, 4) + _reply(serial))  # a signal first


@pytest.fixture
def bus_path() -> Iterator[str]:
    with tempfile.TemporaryDirectory() as d:
        yield os.path.join(d, "bus")


def test_acquire_asks_for_screen_settings_only(bus_path: str) -> None:
    """Rule: the inhibition type is ChangeScreenSettings (4) and nothing else, so the
    session still locks. kde-inhibit --screenSaver blocks locking too: that is the
    behaviour this helper exists to avoid. Also: a signal arriving before the reply
    is skipped, not taken for the answer."""
    bus = FakeBus(bus_path)
    inh = ka.Inhibitor(bus_path, "reason text")
    inh.acquire()
    assert inh.held
    assert [m for m, _ in bus.calls] == ["Hello", "GetNameOwner", "AddInhibition"]
    body = bus.calls[2][1]
    assert struct.unpack_from("<I", body, 0) == (4,)
    assert b"sink-keepawake" in body and b"reason text" in body
    inh.release()
    assert not inh.held
    assert bus.closed.wait(2), (
        "release must close the connection: that is what frees the inhibition"
    )


def test_refused_inhibition_is_an_error_and_holds_nothing(bus_path: str) -> None:
    """Control: an error reply raises BusError and leaves nothing held."""
    FakeBus(bus_path, fail_member="AddInhibition")
    inh = ka.Inhibitor(bus_path, "r")
    with pytest.raises(ka.BusError, match="Denied"):
        inh.acquire()
    assert not inh.held


# ── main loop ────────────────────────────────────────────────────────────────


class FakeInhibitor:
    def __init__(self, fail_first: int = 0, lost_at: int = -1) -> None:
        self.held = False
        self.events: list[str] = []
        self.fail_first = fail_first
        self.lost_at = lost_at  # the n-th still_held() check reports the inhibition gone
        self.checks = 0

    def still_held(self) -> bool:
        self.checks += 1
        return self.held and self.checks != self.lost_at

    def acquire(self) -> None:
        if self.fail_first:
            self.fail_first -= 1
            self.events.append("fail")
            raise OSError("bus not ready")
        self.held = True
        self.events.append("acquire")

    def release(self) -> None:
        if self.held:
            self.events.append("release")
        self.held = False


def _drive(states: list[str | None], inh: FakeInhibitor, min_seconds: float = 0.0) -> None:
    it = iter(states)
    clock = iter(float(i) for i in range(len(states) + 1))
    remaining = [len(states)]

    def keep_going() -> bool:
        remaining[0] -= 1
        return remaining[0] >= 0

    ka.run(
        SINK,
        1.0,
        ka.Decider(min_seconds),
        inh,
        read_state=lambda _s: next(it),
        clock=lambda: next(clock),
        sleep=lambda _s: None,
        keep_going=keep_going,
    )


def test_loop_holds_while_playing_and_releases_when_it_stops() -> None:
    """Rule: one acquire per playback, a release when it stops, and a release on exit."""
    inh = FakeInhibitor()
    _drive(["RUNNING", "RUNNING", "IDLE", "SUSPENDED", "RUNNING"], inh)
    assert inh.events == ["acquire", "release", "acquire", "release"]


def test_loop_never_acquires_without_playback() -> None:
    """Control: an output that never plays never holds the screen on."""
    inh = FakeInhibitor()
    _drive(["SUSPENDED", "IDLE", None], inh)
    assert inh.events == []


def test_failed_acquire_is_retried_not_fatal() -> None:
    """Rule: a bus that is not ready yet (login race) is retried on the next poll."""
    inh = FakeInhibitor(fail_first=1)
    _drive(["RUNNING", "RUNNING", "RUNNING"], inh)
    assert inh.events == ["fail", "acquire", "release"]


def test_lost_inhibition_is_taken_again_while_playing() -> None:
    """Rule: if PowerDevil restarts mid-playback the inhibition is gone while this
    side still believes it holds it; the loop must notice and acquire again."""
    inh = FakeInhibitor(lost_at=2)
    _drive(["RUNNING", "RUNNING", "RUNNING", "RUNNING"], inh)
    assert inh.events == ["acquire", "release", "acquire", "release"]


def test_held_inhibition_is_kept_while_it_is_still_there() -> None:
    """Control: a healthy inhibition is not dropped and retaken on every poll."""
    inh = FakeInhibitor()
    _drive(["RUNNING", "RUNNING", "RUNNING", "RUNNING"], inh)
    assert inh.events == ["acquire", "release"]


def test_still_held_follows_powerdevils_owner(bus_path: str) -> None:
    """Rule: the check compares PowerDevil's unique bus name with the one seen at
    acquire; a new name means a restart, which forgot the inhibition."""
    bus = FakeBus(bus_path)
    inh = ka.Inhibitor(bus_path, "r")
    inh.acquire()
    assert inh.still_held() is True
    bus.owner = ":1.99"
    assert inh.still_held() is False
    inh.release()


def test_unreadable_sound_server_reads_as_not_playing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a hung or missing `pactl` is "not playing" for that poll, never an
    exception that ends the service (and with it the inhibition)."""

    def hang(*_a: object, **_k: object) -> None:
        raise ka.subprocess.TimeoutExpired(cmd="pactl", timeout=10)

    def missing(*_a: object, **_k: object) -> None:
        raise FileNotFoundError("pactl")

    for fake in (hang, missing):
        monkeypatch.setattr(ka.subprocess, "run", fake)
        assert ka.read_sink_state(SINK) is None


def test_negative_minimum_names_the_accepted_bound() -> None:
    """Rule: the message for KEEPAWAKE_MIN_SECONDS says zero is allowed, since it is."""
    with pytest.raises(ka.ConfigError, match="zero or more"):
        ka.read_config({"KEEPAWAKE_SINK": SINK, "KEEPAWAKE_MIN_SECONDS": "-1"})
    with pytest.raises(ka.ConfigError, match="greater than zero"):
        ka.read_config({"KEEPAWAKE_SINK": SINK, "KEEPAWAKE_INTERVAL": "-1"})


def test_failed_handshake_closes_the_socket(bus_path: str) -> None:
    """Rule: a refused handshake closes its socket, or every retry at login leaks one."""
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(bus_path)
    server.listen(1)

    def refuse() -> None:
        conn, _ = server.accept()
        with conn:
            conn.recv(256)
            conn.sendall(b"REJECTED EXTERNAL\r\n")

    threading.Thread(target=refuse, daemon=True).start()
    opened: list[socket.socket] = []
    real = socket.socket

    def tracking(*a: Any, **k: Any) -> socket.socket:
        s = real(*a, **k)
        opened.append(s)
        return s

    ka.socket.socket = tracking
    try:
        with pytest.raises(ka.BusError, match="refused"):
            ka.Connection(bus_path)
    finally:
        ka.socket.socket = real
    assert opened and opened[0].fileno() == -1, "the socket must be closed"
    server.close()


def test_non_finite_numbers_refuse() -> None:
    """Rule: nan and inf are refused (exit 2). nan as the minimum never inhibits
    and looks like "nothing is playing"; inf as the interval never polls again."""
    for key in ("KEEPAWAKE_INTERVAL", "KEEPAWAKE_MIN_SECONDS"):
        for raw in ("nan", "inf", "-inf"):
            with pytest.raises(ka.ConfigError, match=key):
                ka.read_config({"KEEPAWAKE_SINK": SINK, key: raw})


def test_malformed_reply_is_a_bus_error(bus_path: str) -> None:
    """Rule: a reply the parser cannot read is a BusError, which the loop retries,
    never a struct.error that ends the service. Control: the same call with a
    well-formed reply succeeds (test_still_held_follows_powerdevils_owner)."""
    bus = FakeBus(bus_path)
    inh = ka.Inhibitor(bus_path, "r")
    inh.acquire()
    bus.owner_body_missing = True
    assert inh.still_held() is False
    with pytest.raises(ka.BusError, match="malformed"):
        assert inh.conn is not None
        inh.conn.name_owner(ka.POLICY_SERVICE)
    inh.release()
