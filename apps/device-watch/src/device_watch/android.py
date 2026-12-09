"""An Android device over adb: the first device backend.

Every command it runs is listed in the README, with what it reads. All are read-only on the
device; the one write on this machine is ``adb connect`` to an endpoint the device itself
advertises over mDNS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase

from device_watch.ports import Need, State
from device_watch.runner import Result, Run

TLS_CONNECT = "_adb-tls-connect._tcp"
KEYGUARD = re.compile(
    r"\b(?:mDreamingLockscreen|mShowingLockscreen|isStatusBarKeyguard|isKeyguardShowing)=(true|false)"
    r"|KeyguardServiceDelegate\s+showing=(true|false)"
)
"""The lock markers of ``dumpsys window`` across versions. Any ``true`` is locked; unlocked
needs at least one recognised ``false``. A dump that names none is unknown, never unlocked."""
AWAKE = "mWakefulness=Awake"
RESUMED = re.compile(r"\b(?:topResumedActivity|mResumedActivity|ResumedActivity)\b")
RECORD = re.compile(r"ActivityRecord\{(\w+) u\d+ ([A-Za-z0-9_.]+)/")
TASK_OF = re.compile(r"\bt(\d+)\b")
MODE = re.compile(r"\bmode=([a-z-]+)")
TASK = re.compile(r"^\s*\*\s*Task\{\w+ #(\d+)\b(.*)$")
VISIBLE = re.compile(r"\bvisible=(true|false)\b")
ROOT = re.compile(r"\brootTaskId=(\d+)\b")


def unlocked(window: str) -> bool | None:
    """``False`` on any lock marker, ``True`` only on a recognised "not locked" one."""
    found = [a or b for a, b in KEYGUARD.findall(window)]
    if "true" in found:
        return False
    return True if found else None


@dataclass
class Task:
    """One ``* Task{… #id … visible=… mode=…}`` header of ``dumpsys activity activities``."""

    mode: str = ""
    visible: bool | None = None
    root: str = ""


def tasks(activities: str) -> dict[str, Task]:
    """Every task header, by id. A task listed twice is visible if either listing says so."""
    found: dict[str, Task] = {}
    for line in activities.splitlines():
        header = TASK.match(line)
        if not header:
            continue
        rest = header.group(2)
        mode, visible, root = MODE.search(rest), VISIBLE.search(rest), ROOT.search(rest)
        task = found.setdefault(header.group(1), Task())
        task.mode = task.mode or (mode.group(1) if mode else "")
        if visible is not None and task.visible is not True:
            task.visible = visible.group(1) == "true"
        task.root = task.root or (root.group(1) if root else "")
    return found


def resumed(activities: str) -> str | None:
    """The package of the one app on screen, or ``None`` when that cannot be shown.

    A screenshot captures the whole display, so the app must be alone on it:

    * exactly one resumed activity record (split screen resumes two);
    * its own task's header says ``mode=fullscreen``;
    * no other task is visible: a freeform or multi-window task beside it, a translucent app
      over it. A header without ``visible=`` counts as visible;
    * no pinned task at all: a picture-in-picture window is *paused*, not resumed, and is on
      screen all the same.

    Without task headers none of this can be checked, and the answer is ``None``.
    """
    records: dict[str, tuple[str, str]] = {}
    for line in activities.splitlines():
        if not RESUMED.search(line):
            continue
        # The LAST ``t<id>`` on the line is the task: a package or class may itself hold
        # ``t<digits>`` (``com.t1.client``), and the id comes after them in every layout.
        record, task_ids = RECORD.search(line), TASK_OF.findall(line)
        mode = MODE.search(line)
        if not record or not task_ids or (mode and mode.group(1) != "fullscreen"):
            return None
        records[record.group(1)] = (record.group(2), task_ids[-1])
    if len(records) != 1:
        return None
    [(package, own)] = records.values()
    found = tasks(activities)
    if own not in found or found[own].mode != "fullscreen":
        return None
    allowed = {own, found[own].root}
    for number, task in found.items():
        if task.mode == "pinned":
            return None
        if number not in allowed and task.visible is not False:
            return None
    return package


@dataclass
class Android:
    """Android over adb.

    ``serial`` is a glob over adb serials and mDNS instance names; ``None`` means the first
    device adb lists that is not an emulator.
    """

    adb: str
    run: Run
    serial: str | None = None
    emulators: bool = False
    mdns: bool = True
    timeout: float = 5.0
    shot_timeout: float = 15.0
    kind: str = "android"

    # --- the port -----------------------------------------------------------------
    def probe(self) -> State:
        serial = self._find()
        if not serial or not self._adb("-s", serial, "get-state").ok:
            return State(connected=False)
        wifi = self._shell(serial, "settings", "get", "global", "adb_wifi_enabled")
        power = self._shell(serial, "dumpsys", "power")
        window = self._shell(serial, "dumpsys", "window")
        return State(
            connected=True,
            serial=serial,
            wireless_debugging=None if wifi is None else wifi.strip() == "1",
            screen_on=None if power is None else AWAKE in power,
            unlocked=None if window is None else unlocked(window),
        )

    def foreground(self, serial: str) -> str | None:
        found = self._shell(serial, "dumpsys", "activity", "activities")
        return None if found is None else resumed(found)

    def screenshot(self, serial: str) -> bytes:
        done = self.run([self.adb, "-s", serial, "exec-out", "screencap", "-p"], self.shot_timeout)
        return done.out if done.ok else b""

    def asks(self, need: Need, state: State) -> str:
        if need == "adb" or not state.connected:
            return "wireless debugging" + ("" if need == "adb" else " and the screen unlocked")
        return "the screen unlocked"

    # --- adb ----------------------------------------------------------------------
    def _adb(self, *args: str) -> Result:
        return self.run([self.adb, *args], self.timeout)

    def _shell(self, serial: str, *args: str) -> str | None:
        done = self.run([self.adb, "-s", serial, "shell", *args], self.timeout)
        return done.text if done.ok else None

    def _devices(self) -> list[str]:
        """Serials adb lists as ``device`` (not offline, not unauthorized), in its order."""
        done = self.run([self.adb, "devices"], self.timeout)
        found = []
        for line in done.text.splitlines()[1:] if done.ok else []:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                if parts[0].startswith("emulator-") and not self.emulators:
                    continue
                found.append(parts[0])
        return found

    def _advertised(self) -> list[str]:
        """``host:port`` of each wireless-debugging endpoint on the network that matches."""
        done = self.run([self.adb, "mdns", "services"], self.timeout)
        found = []
        for line in done.text.splitlines() if done.ok else []:
            parts = line.split()
            if len(parts) >= 3 and parts[1] == TLS_CONNECT and self._matches(parts[0]):
                found.append(parts[2])
        return found

    def _matches(self, name: str) -> bool:
        return self.serial is None or fnmatchcase(name, self.serial)

    def _find(self) -> str:
        devices = self._devices()
        chosen = next((s for s in devices if self._matches(s)), "")
        if chosen or not self.mdns:
            return chosen
        endpoints = self._advertised()
        if not endpoints:
            return ""
        # Connected earlier by address: adb lists the address, not the mDNS name it came from.
        known = next((e for e in endpoints if e in devices), "")
        if known:
            return known
        self.run([self.adb, "connect", endpoints[0]], self.timeout)
        devices = self._devices()
        return next((s for s in devices if s == endpoints[0] or self._matches(s)), "")
