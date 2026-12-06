#!/usr/bin/env python3
"""Keep the screen on while sound plays through one chosen output, on KDE Plasma.

Plasma counts only keyboard and pointer input as activity, so music alone does
not stop the screen from turning off. When the speakers are inside the monitor,
that is the music stopping too: the monitor mutes them when it sleeps.

This helper polls the state of ONE sink and, while it has been RUNNING for at
least KEEPAWAKE_MIN_SECONDS, holds a PowerDevil inhibition of type
ChangeScreenSettings only. That type stops the screen dimming and turning off.
It is not meant to stop the session from locking: locking has its own timer,
and a session left alone should still lock.

`kde-inhibit --screenSaver` is not used because it calls
org.freedesktop.ScreenSaver.Inhibit, which blocks locking as well.

The inhibition is held by an open D-Bus connection and released by closing it,
so a crash or a kill releases it too. Stdlib only: no D-Bus binding is needed
for one method call.

Configuration, read from the environment:
  KEEPAWAKE_SINK         sink name as `pactl list sinks short` prints it. Required.
  KEEPAWAKE_INTERVAL     seconds between polls (default 5).
  KEEPAWAKE_MIN_SECONDS  RUNNING this long before inhibiting (default 5), so a
                         notification sound does not hold the screen on.
"""

from __future__ import annotations

import math
import os
import signal
import socket
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from types import FrameType

ENV_SINK = "KEEPAWAKE_SINK"
ENV_INTERVAL = "KEEPAWAKE_INTERVAL"
ENV_MIN_SECONDS = "KEEPAWAKE_MIN_SECONDS"

POLICY_SERVICE = "org.kde.Solid.PowerManagement.PolicyAgent"
POLICY_PATH = "/org/kde/Solid/PowerManagement/PolicyAgent"
POLICY_IFACE = "org.kde.Solid.PowerManagement.PolicyAgent"
CHANGE_SCREEN_SETTINGS = 4  # PolicyAgent type: dim and turn off the screen; not locking
APP_NAME = "sink-keepawake"

RUNNING = "RUNNING"
BUS_SERVICE = "org.freedesktop.DBus"


class ConfigError(Exception):
    """A required setting is missing or invalid; the message names the variable."""


class BusError(Exception):
    """The session bus refused a step or answered with an error."""


# ── configuration ────────────────────────────────────────────────────────────


def read_config(env: dict[str, str]) -> tuple[str, float, float]:
    """Return (sink, interval, min_seconds). No default sink: refuse instead."""
    sink = env.get(ENV_SINK, "").strip()
    if not sink:
        raise ConfigError(
            f"{ENV_SINK} is not set: name the sink to watch (see `pactl list sinks short`)"
        )
    return (
        sink,
        _positive(env, ENV_INTERVAL, 5.0),
        _positive(env, ENV_MIN_SECONDS, 5.0, allow_zero=True),
    )


def _positive(env: dict[str, str], key: str, default: float, allow_zero: bool = False) -> float:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a number of seconds, got {raw!r}") from None
    if not math.isfinite(value):
        raise ConfigError(f"{key} must be a finite number of seconds, got {raw!r}")
    if value < 0 or (value == 0 and not allow_zero):
        bound = "zero or more" if allow_zero else "greater than zero"
        raise ConfigError(f"{key} must be {bound}, got {raw!r}")
    return value


# ── sink state ───────────────────────────────────────────────────────────────


def parse_sink_state(listing: str, sink: str) -> str | None:
    """State column of `sink` in `pactl list sinks short`, or None when absent.

    Columns are tab-separated: index, name, driver, sample spec, state.
    """
    for line in listing.splitlines():
        cols = line.split("\t")
        if len(cols) >= 5 and cols[1] == sink:
            return cols[-1].strip()
    return None


def read_sink_state(sink: str) -> str | None:
    """None when the sound server cannot be read: a slow or restarting server
    counts as "not playing" for that poll instead of ending the service."""
    try:
        out = subprocess.run(
            ["pactl", "list", "sinks", "short"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return parse_sink_state(out.stdout, sink)


class Decider:
    """Hold only after the sink has been RUNNING continuously for `min_seconds`."""

    def __init__(self, min_seconds: float) -> None:
        self.min_seconds = min_seconds
        self.running_since: float | None = None

    def update(self, state: str | None, now: float) -> bool:
        if state != RUNNING:
            self.running_since = None
            return False
        if self.running_since is None:
            self.running_since = now
        return now - self.running_since >= self.min_seconds


# ── minimal D-Bus client (little-endian, method calls only) ─────────────────

_HDR_PATH, _HDR_IFACE, _HDR_MEMBER, _HDR_ERROR, _HDR_REPLY_SERIAL = 1, 2, 3, 4, 5
_HDR_DEST, _HDR_SIGNATURE = 6, 8
_TYPE_CALL, _TYPE_RETURN, _TYPE_ERROR = 1, 2, 3


class _Writer:
    def __init__(self) -> None:
        self.buf = bytearray()

    def align(self, n: int) -> None:
        self.buf += b"\0" * (-len(self.buf) % n)

    def byte(self, v: int) -> None:
        self.buf.append(v)

    def u32(self, v: int) -> None:
        self.align(4)
        self.buf += struct.pack("<I", v)

    def string(self, s: str) -> None:
        data = s.encode()
        self.u32(len(data))
        self.buf += data + b"\0"

    def signature(self, s: str) -> None:
        data = s.encode()
        self.byte(len(data))
        self.buf += data + b"\0"


def marshal_body(signature: str, args: tuple[int | str, ...]) -> bytes:
    """Body for the subset used here: `u` and `s` arguments only."""
    w = _Writer()
    if len(signature) != len(args):
        raise ValueError("signature and arguments differ in length")
    for code, arg in zip(signature, args, strict=True):
        if code == "u" and isinstance(arg, int):
            w.u32(arg)
        elif code == "s" and isinstance(arg, str):
            w.string(arg)
        else:
            raise ValueError(f"unsupported argument {code!r}={arg!r}")
    return bytes(w.buf)


def marshal_call(
    serial: int,
    dest: str,
    path: str,
    iface: str,
    member: str,
    signature: str = "",
    body: bytes = b"",
) -> bytes:
    fields: list[tuple[int, str, str]] = [
        (_HDR_PATH, "o", path),
        (_HDR_IFACE, "s", iface),
        (_HDR_MEMBER, "s", member),
        (_HDR_DEST, "s", dest),
    ]
    if signature:
        fields.append((_HDR_SIGNATURE, "g", signature))
    arr = _Writer()
    # the array's offset in the message is 16, a multiple of 8: aligning in `arr`
    # alone gives the same padding as aligning in the whole message
    for code, sig, value in fields:
        arr.align(8)
        arr.byte(code)
        arr.signature(sig)
        if sig == "g":
            arr.signature(value)
        else:
            arr.string(value)
    msg = _Writer()
    msg.buf += struct.pack("<BBBBIII", ord("l"), _TYPE_CALL, 0, 1, len(body), serial, len(arr.buf))
    msg.buf += arr.buf
    msg.align(8)
    msg.buf += body
    return bytes(msg.buf)


def parse_header(msg: bytes) -> tuple[int, dict[int, int | str], bytes]:
    """(message type, header fields, body) of one complete little-endian message."""
    if msg[0:1] != b"l":
        raise BusError("big-endian message: not supported")
    mtype = msg[1]
    body_len, _serial, arr_len = struct.unpack_from("<III", msg, 4)
    fields: dict[int, int | str] = {}
    pos, end = 16, 16 + arr_len
    while pos < end:
        pos += -pos % 8
        code = msg[pos]
        siglen = msg[pos + 1]
        sig = msg[pos + 2 : pos + 2 + siglen].decode()
        pos += 3 + siglen
        if sig in ("s", "o"):
            pos += -pos % 4
            (n,) = struct.unpack_from("<I", msg, pos)
            fields[code] = msg[pos + 4 : pos + 4 + n].decode()
            pos += 5 + n
        elif sig == "g":
            n = msg[pos]
            fields[code] = msg[pos + 1 : pos + 1 + n].decode()
            pos += 2 + n
        elif sig == "u":
            pos += -pos % 4
            (fields[code],) = struct.unpack_from("<I", msg, pos)
            pos += 4
        else:
            raise BusError(f"unexpected header field type {sig!r}")
    body_start = end + (-end % 8)
    return mtype, fields, msg[body_start : body_start + body_len]


def parse_string(body: bytes) -> str:
    """The single `s` argument of a reply body."""
    (n,) = struct.unpack_from("<I", body, 0)
    return body[4 : 4 + int(n)].decode()


def message_length(head: bytes) -> int:
    """Total length of a message from its first 16 bytes."""
    body_len, _serial, arr_len = struct.unpack_from("<III", head, 4)
    header = 16 + int(arr_len)
    return header + (-header % 8) + int(body_len)


def session_bus_path(env: dict[str, str]) -> str:
    addr = env.get("DBUS_SESSION_BUS_ADDRESS", "")
    for part in addr.split(";"):
        if part.startswith("unix:"):
            for kv in part[5:].split(","):
                if kv.startswith("path="):
                    return kv[5:]
    runtime = env.get("XDG_RUNTIME_DIR")
    if runtime:
        return os.path.join(runtime, "bus")
    raise ConfigError("neither DBUS_SESSION_BUS_ADDRESS (unix:path=…) nor XDG_RUNTIME_DIR is set")


class Connection:
    """One authenticated session-bus connection; closing it releases what it holds."""

    def __init__(self, path: str) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.serial = 0
        try:
            self.sock.settimeout(10)
            self.sock.connect(path)
            uid = str(os.getuid()).encode().hex().encode()
            self.sock.sendall(b"\0AUTH EXTERNAL " + uid + b"\r\n")
            if not self._readline().startswith(b"OK "):
                raise BusError("session bus refused EXTERNAL authentication")
            self.sock.sendall(b"BEGIN\r\n")
            self.call(BUS_SERVICE, "/org/freedesktop/DBus", BUS_SERVICE, "Hello")
        except BaseException:
            self.sock.close()
            raise

    def name_owner(self, name: str) -> str:
        """Unique bus name that owns `name`; BusError when nobody does."""
        body = self.call(
            BUS_SERVICE, "/org/freedesktop/DBus", BUS_SERVICE, "GetNameOwner", "s", (name,)
        )
        try:
            return parse_string(body)
        except (struct.error, UnicodeDecodeError) as exc:
            raise BusError(f"GetNameOwner: malformed reply: {exc}") from exc

    def _readline(self) -> bytes:
        data = b""
        while not data.endswith(b"\r\n"):
            chunk = self.sock.recv(1)
            if not chunk:
                raise BusError("session bus closed during authentication")
            data += chunk
        return data

    def _recv_exact(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise BusError("session bus closed the connection")
            data += chunk
        return data

    def call(
        self,
        dest: str,
        path: str,
        iface: str,
        member: str,
        signature: str = "",
        args: tuple[int | str, ...] = (),
    ) -> bytes:
        """Send a method call and return the reply body; signals in between are skipped."""
        self.serial += 1
        body = marshal_body(signature, args) if signature else b""
        self.sock.sendall(marshal_call(self.serial, dest, path, iface, member, signature, body))
        while True:
            head = self._recv_exact(16)
            try:
                msg = head + self._recv_exact(message_length(head) - 16)
                mtype, fields, reply = parse_header(msg)
            except (struct.error, IndexError, UnicodeDecodeError) as exc:
                raise BusError(f"{member}: malformed message from the bus: {exc}") from exc
            if fields.get(_HDR_REPLY_SERIAL) != self.serial:
                continue
            if mtype == _TYPE_ERROR:
                raise BusError(f"{member}: {fields.get(_HDR_ERROR)}")
            return reply

    def close(self) -> None:
        self.sock.close()


class Inhibitor:
    def __init__(self, bus_path: str, reason: str) -> None:
        self.bus_path = bus_path
        self.reason = reason
        self.conn: Connection | None = None
        self.owner = ""  # PowerDevil's unique bus name when the inhibition was taken

    @property
    def held(self) -> bool:
        return self.conn is not None

    def still_held(self) -> bool:
        """False when the bus connection died, PowerDevil restarted since acquire,
        or its answer could not be read.

        A restarted PowerDevil has a new unique name and has forgotten the
        inhibition, while this side's connection is still open and looks fine.
        """
        if self.conn is None:
            return False
        try:
            return self.conn.name_owner(POLICY_SERVICE) == self.owner
        except (OSError, BusError):
            return False

    def acquire(self) -> None:
        conn = Connection(self.bus_path)
        try:
            self.owner = conn.name_owner(POLICY_SERVICE)
            conn.call(
                POLICY_SERVICE,
                POLICY_PATH,
                POLICY_IFACE,
                "AddInhibition",
                "uss",
                (CHANGE_SCREEN_SETTINGS, APP_NAME, self.reason),
            )
        except BaseException:
            conn.close()
            raise
        self.conn = conn

    def release(self) -> None:
        if self.conn is not None:
            self.conn.close()  # PowerDevil drops the inhibition with its owner
            self.conn = None


# ── main loop ────────────────────────────────────────────────────────────────


def run(
    sink: str,
    interval: float,
    decider: Decider,
    inhibitor: Inhibitor,
    read_state: Callable[[str], str | None] = read_sink_state,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    keep_going: Callable[[], bool] = lambda: True,
) -> None:
    while keep_going():
        want = decider.update(read_state(sink), clock())
        if want and inhibitor.held and not inhibitor.still_held():
            inhibitor.release()
            log("inhibition lost (bus error or PowerDevil restarted): taking it again")
        if want and not inhibitor.held:
            try:
                inhibitor.acquire()
                log(f"holding screen on: {sink} is playing")
            except (OSError, BusError) as exc:
                log(f"could not inhibit, will retry: {exc}")
        elif not want and inhibitor.held:
            inhibitor.release()
            log(f"released: {sink} stopped playing")
        sleep(interval)
    inhibitor.release()


def log(message: str) -> None:
    print(message, flush=True)


def main() -> int:
    env = dict(os.environ)
    try:
        sink, interval, min_seconds = read_config(env)
        bus_path = session_bus_path(env)
    except ConfigError as exc:
        print(f"sink-keepawake: {exc}", file=sys.stderr)
        return 2

    stop = False

    def on_signal(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    log(f"watching {sink} every {interval:g}s (inhibit after {min_seconds:g}s of playback)")
    run(
        sink,
        interval,
        Decider(min_seconds),
        Inhibitor(bus_path, f"Sound is playing through {sink}"),
        keep_going=lambda: not stop,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
