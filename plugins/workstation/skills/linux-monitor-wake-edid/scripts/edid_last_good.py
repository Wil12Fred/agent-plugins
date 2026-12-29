#!/usr/bin/env python3
"""Keep each connected monitor's last good EDID as the kernel's EDID override.

A monitor that answers with a corrupt EDID while it wakes makes the kernel fall
back to 640x480, and the desktop resizes every window to fit. With an override
set, the kernel no longer depends on that answer.

The monitor is still asked directly over I2C on every display change, which the
override does not hide. A valid answer from a different monitor releases the old
copy; a corrupt answer is ignored.

Runs as root (debugfs and I2C). Stdlib only.

  --dry-run   say what would be held, write nothing
  --clear     remove every override and exit
"""

from __future__ import annotations

import fcntl
import os
import re
import select
import subprocess
import sys
from pathlib import Path

HEADER = bytes.fromhex("00ffffffffffff00")
BLOCK = 128
I2C_SLAVE = 0x0703
EDID_ADDRESS = 0x50
SETTLE_SECONDS = 3.0

DRM = Path("/sys/class/drm")
DEBUGFS = Path("/sys/kernel/debug/dri")


def block_ok(block: bytes) -> bool:
    return len(block) == BLOCK and sum(block) % 256 == 0


def base_ok(block: bytes) -> bool:
    return block_ok(block) and block.startswith(HEADER)


def valid(edid: bytes) -> bool:
    """The base block, every extension it announces, and all their checksums."""
    if not base_ok(edid[:BLOCK]) or len(edid) != BLOCK * (edid[126] + 1):
        return False
    return all(block_ok(edid[i : i + BLOCK]) for i in range(0, len(edid), BLOCK))


def read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def connectors(drm: Path) -> list[Path]:
    return sorted(p for p in drm.glob("card*-*") if re.fullmatch(r"card\d+-.+", p.name))


def control(connector: Path, debugfs: Path) -> Path:
    card, name = connector.name.split("-", 1)
    return debugfs / card.removeprefix("card") / name / "edid_override"


def read_wire(connector: Path) -> bytes:
    """The base block as the monitor answers it now, or b"" when it cannot be read."""
    link = connector / "ddc"
    if not link.exists():
        return b""
    try:
        fd = os.open(f"/dev/{link.resolve().name}", os.O_RDWR)
    except OSError:
        return b""
    try:
        fcntl.ioctl(fd, I2C_SLAVE, EDID_ADDRESS)
        os.write(fd, b"\0")
        return os.read(fd, BLOCK)
    except OSError:
        return b""
    finally:
        os.close(fd)


def say(text: str) -> None:
    print(text, flush=True)


def sync(held: dict[str, bytes], dry: bool, drm: Path = DRM, debugfs: Path = DEBUGFS) -> None:
    for connector in connectors(drm):
        name = connector.name
        if read(connector / "status").strip() != b"connected":
            continue
        if name in held:
            wire = read_wire(connector)
            if not base_ok(wire) or wire == held[name][:BLOCK]:
                continue  # the same monitor, or an answer not worth trusting
            say(f"{name}: a different monitor, releasing the old EDID")
            del held[name]
            if not dry:
                control(connector, debugfs).write_bytes(b"reset")
                (connector / "status").write_text("detect")
        edid = read(connector / "edid")
        if not valid(edid):
            say(f"{name}: no valid EDID to hold yet ({len(edid)} bytes)")
            continue
        if not dry:
            control(connector, debugfs).write_bytes(edid)
        held[name] = edid
        say(f"{name}: {'would hold' if dry else 'holding'} {len(edid)} bytes")


def clear(drm: Path = DRM, debugfs: Path = DEBUGFS) -> None:
    for connector in connectors(drm):
        path = control(connector, debugfs)
        if path.exists():
            path.write_bytes(b"reset")


def watch(held: dict[str, bytes]) -> int:
    """Sync once per burst of display events, after the burst goes quiet."""
    with subprocess.Popen(
        ["udevadm", "monitor", "--kernel", "--subsystem-match=drm"], stdout=subprocess.PIPE
    ) as monitor:
        assert monitor.stdout is not None
        fd = monitor.stdout.fileno()
        while os.read(fd, 65536):
            while select.select([fd], [], [], SETTLE_SECONDS)[0]:
                if not os.read(fd, 65536):
                    return 1
            sync(held, dry=False)
    return 1  # udevadm ended: let the unit restart us


def main(argv: list[str]) -> int:
    unknown = set(argv) - {"--dry-run", "--clear"}
    if unknown:
        print(f"unknown option: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    if "--clear" in argv:
        clear()
        return 0
    held: dict[str, bytes] = {}
    if "--dry-run" in argv:
        sync(held, dry=True)
        return 0
    if os.geteuid() != 0:
        print("needs root: it writes the kernel's EDID override in debugfs", file=sys.stderr)
        return 2
    sync(held, dry=False)
    return watch(held)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

