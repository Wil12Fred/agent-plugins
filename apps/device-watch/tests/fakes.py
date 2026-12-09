"""A fake adb and a fake kdeconnect-cli, over one JSON-able state. No test touches a device.

The same :func:`answer` runs in-process (:class:`FakeRun`) and as programs on disk
(:func:`install`), so the CLI is tested through the real runner and real subprocesses.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from device_watch.runner import Result

PNG = b"\x89PNG\r\n\x1a\n" + b"fake image"
HEADER = (
    "  * Task{{{hash} #{id} type={kind} A=10{id}:{package} U=0 visible={visible}"
    " visibleRequested={visible} mode={mode} bound=Rect(0, 0 - 1080, 2400) translucent=false"
    " sz=1 embedded=false}}\n"
)
RECORD = "ActivityRecord{{{hash} u0 {package}/.MainActivity}} mOccludesParent=true t{id}}}"


def task(
    id: int, package: str, *, mode: str = "fullscreen", visible: bool = True, state: str = ""
) -> dict[str, Any]:
    """One task. ``state`` is ``resumed``, ``paused`` (a picture-in-picture player) or ""."""
    return {"id": id, "package": package, "mode": mode, "visible": visible, "state": state}


def activities(front: str, mode: str = "fullscreen", extra: Sequence[dict[str, Any]] = ()) -> str:
    """``dumpsys activity activities`` in the layout Android prints: a ``* Task{… #id …
    visible=… mode=…}`` header per task, ``mode=`` on the header and not on the record lines,
    the resumed record carrying its task as ``t<id>``, and a stopped home task underneath.

    ``front`` is one package, or several joined by ``+`` (split screen: each resumed).
    ``extra`` tasks go on top, e.g. a pinned player.
    """
    shown = [
        task(37467 + i, package, mode=mode, state="resumed")
        for i, package in enumerate(front.split("+"))
    ]
    home = task(6, "org.example.launcher", visible=False)
    lines = ["ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)", "Display #0:"]
    resumed = []
    for t in [*extra, *shown, home]:
        record = RECORD.format(hash=f"{t['id']:x}", **t)
        lines.append(
            HEADER.format(
                hash=f"{t['id']:x}f", kind="standard", **{**t, "visible": str(t["visible"]).lower()}
            ).rstrip()
        )
        if t["state"] == "resumed":
            lines.append(f"    mResumedActivity: {record}")
            resumed.append(record)
        elif t["state"] == "paused":
            lines.append(f"    mPausedActivity: {record}")
        lines.append(f"    * Hist  #0: {record}")
    lines.append(f"  topResumedActivity={resumed[0]}" if resumed else "")
    lines.append("  Resumed activities in task display areas (from top to bottom):")
    lines += [f"    ResumedActivity: {r}" for r in resumed]
    return "\n".join(lines) + "\n"


def phone(**changes: Any) -> dict[str, Any]:
    """A ready phone: listed, wireless debugging on, awake, unlocked, the app in front."""
    state: dict[str, Any] = {
        "devices": [["192.0.2.10:40001", "device"]],
        "mdns": [],
        "connect": {},
        "wifi": "1",
        "awake": True,
        "locked": False,
        "fronts": ["org.example.app"],
        "mode": "fullscreen",
        "tasks": [],
        "png": PNG.decode("latin-1"),
        "fail": [],
        "kde": ["kde0001"],
        "pushes": [],
        "calls": [],
    }
    state.update(changes)
    return state


def answer(state: dict[str, Any], argv: Sequence[str]) -> tuple[int, bytes]:
    """What the program in ``argv[0]`` would print, changing ``state`` as the real one would."""
    program = Path(argv[0]).name
    args = list(argv[1:])
    state["calls"].append([program, *args])
    if program.startswith("kdeconnect"):
        return _kde(state, args)
    serial = ""
    if args[:1] == ["-s"]:
        serial, args = args[1], args[2:]
    if " ".join(args) in state["fail"]:
        return 1, b""
    listed = {s for s, st in state["devices"] if st == "device"}
    if serial and serial not in listed:
        return 1, b"error: device not found\n"
    if args == ["devices"]:
        rows = "".join(f"{s}\t{st}\n" for s, st in state["devices"])
        return 0, f"List of devices attached\n{rows}\n".encode()
    if args == ["mdns", "services"]:
        rows = "".join("\t".join(row) + "\n" for row in state["mdns"])
        return 0, f"List of discovered mdns services\n{rows}".encode()
    if args[:1] == ["connect"]:
        target = state["connect"].get(args[1])
        if target:
            state["devices"].append([target, "device"])
            return 0, f"connected to {target}\n".encode()
        return 1, b"failed to connect\n"
    if args == ["get-state"]:
        return 0, b"device\n"
    if args == ["shell", "settings", "get", "global", "adb_wifi_enabled"]:
        return 0, f"{state['wifi']}\r\n".encode()
    if args == ["shell", "dumpsys", "power"]:
        word = "Awake" if state["awake"] else "Asleep"
        return 0, f"Power Manager State:\n  mWakefulness={word}\n".encode()
    if args == ["shell", "dumpsys", "window"]:
        return 0, f"WINDOW MANAGER\n  mShowingLockscreen={str(state['locked']).lower()}\n".encode()
    if args == ["shell", "dumpsys", "activity", "activities"]:
        fronts = state["fronts"]
        front = fronts.pop(0) if len(fronts) > 1 else fronts[0]
        return 0, activities(front, state["mode"], state["tasks"]).encode()
    if args == ["exec-out", "screencap", "-p"]:
        return 0, state["png"].encode("latin-1")
    return 1, f"fake adb: unknown {args}\n".encode()


def _kde(state: dict[str, Any], args: list[str]) -> tuple[int, bytes]:
    if args == ["-a", "--id-only"]:
        return 0, "".join(f"{d}\n" for d in state["kde"]).encode()
    if args[:1] == ["--device"] and args[2:3] == ["--ping-msg"]:
        if args[1] not in state["kde"]:
            return 1, b""
        state["pushes"].append(args[3])
        return 0, b""
    return 1, b""


class FakeRun:
    """The runner, in-process, over a state dict."""

    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def __call__(self, argv: Sequence[str], timeout: float) -> Result:
        code, out = answer(self.state, argv)
        return Result(code, out)

    def calls(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.state["calls"] if c[1 : 1 + len(prefix)] == list(prefix)]


SCRIPT = """#!{python}
import json, sys
sys.path.insert(0, {here!r})
from fakes import answer
path = {state!r}
with open(path) as f:
    state = json.load(f)
code, out = answer(state, sys.argv)
with open(path, "w") as f:
    json.dump(state, f)
sys.stdout.buffer.write(out)
sys.exit(code)
"""


def install(directory: Path, state: dict[str, Any]) -> tuple[Path, Path, Path]:
    """``adb`` and ``kdeconnect-cli`` on disk over ``state.json``: (adb, kdeconnect, state)."""
    path = directory / "state.json"
    path.write_text(json.dumps(state))
    made = []
    for name in ("adb", "kdeconnect-cli"):
        program = directory / name
        here = str(Path(__file__).parent)
        program.write_text(SCRIPT.format(python=sys.executable, here=here, state=str(path)))
        program.chmod(0o755)
        made.append(program)
    return made[0], made[1], path


def read(path: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(path.read_text())
    return found
