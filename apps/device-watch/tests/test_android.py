"""The Android backend: which device it picks, and what it reads from it."""

from __future__ import annotations

from typing import Any

from fakes import FakeRun, activities, phone, task

from device_watch.android import Android, resumed, unlocked
from device_watch.ports import State


def android(state: dict[str, Any], **options: Any) -> tuple[Android, FakeRun]:
    run = FakeRun(state)
    return Android("adb", run, **options), run


def test_a_ready_phone_reads_as_ready() -> None:
    """Control for every refusal below: listed, wireless debugging on, awake, unlocked."""
    device, _ = android(phone())
    assert device.probe() == State(True, "192.0.2.10:40001", True, True, True)


def test_screen_and_lock_are_read_from_dumpsys() -> None:
    """Rule: screen off and locked are two separate facts, each read from its own dumpsys."""
    asleep, _ = android(phone(awake=False))
    locked, _ = android(phone(locked=True))
    assert asleep.probe().screen_on is False and asleep.probe().unlocked is True
    assert locked.probe().unlocked is False and locked.probe().screen_on is True


def test_a_command_that_fails_is_unknown_not_false() -> None:
    """Rule: a dumpsys that did not answer is ``None``. The script before this read a failed
    grep as "unlocked", which reads exactly like a phone ready for a screenshot."""
    device, _ = android(phone(fail=["shell dumpsys window", "shell dumpsys power"]))
    state = device.probe()
    assert state.connected and state.unlocked is None and state.screen_on is None
    assert not state.satisfies("screen") and state.satisfies("adb")


def test_an_emulator_is_not_the_device_unless_asked() -> None:
    """Rule: an emulator proves nothing about the owner's phone. Control: emulators=True."""
    state = phone(devices=[["emulator-5554", "device"]])
    assert android(state, mdns=False)[0].probe().connected is False
    assert (
        android(phone(devices=[["emulator-5554", "device"]]), emulators=True)[0].probe().connected
    )


def test_an_unauthorized_or_offline_device_is_not_connected() -> None:
    """Rule: only adb's ``device`` state counts; ``unauthorized`` cannot run a command."""
    for st in ("unauthorized", "offline"):
        device, _ = android(phone(devices=[["192.0.2.10:40001", st]]), mdns=False)
        assert device.probe().connected is False, st


def test_the_serial_glob_picks_among_several() -> None:
    """Rule: ``serial`` is a glob, matched in adb's order. Control: unset takes the first."""
    devices = [["192.0.2.10:40001", "device"], ["adb-ZZ99-abc._adb-tls-connect._tcp", "device"]]
    picked, _ = android(phone(devices=devices), serial="adb-ZZ99-*")
    assert picked.probe().serial == "adb-ZZ99-abc._adb-tls-connect._tcp"
    first, _ = android(phone(devices=[list(d) for d in devices]))
    assert first.probe().serial == "192.0.2.10:40001"


def test_an_advertised_endpoint_is_connected_when_nothing_is_listed() -> None:
    """Rule: wireless debugging changes port on every switch-on; the device advertises the new
    one over mDNS, and the probe connects it. Only an endpoint matching ``serial`` is used."""
    state = phone(
        devices=[],
        mdns=[
            ["adb-OTHER-x", "_adb-tls-connect._tcp", "192.0.2.99:41000"],
            ["adb-ZZ99-abc", "_adb-tls-connect._tcp", "192.0.2.10:42000"],
        ],
        connect={"192.0.2.10:42000": "192.0.2.10:42000", "192.0.2.99:41000": "192.0.2.99:41000"},
    )
    device, run = android(state, serial="adb-ZZ99-*")
    assert device.probe().serial == "192.0.2.10:42000"
    assert run.calls("connect") == [["adb", "connect", "192.0.2.10:42000"]]
    # Listed by address now: the next probe finds it without connecting again.
    assert device.probe().connected and len(run.calls("connect")) == 1


def test_no_connect_when_mdns_is_off() -> None:
    """Rule: ``mdns_connect = false`` changes nothing on this machine. Control: above."""
    state = phone(
        devices=[],
        mdns=[["adb-ZZ99-abc", "_adb-tls-connect._tcp", "192.0.2.10:42000"]],
        connect={"192.0.2.10:42000": "192.0.2.10:42000"},
    )
    device, run = android(state, mdns=False)
    assert device.probe().connected is False and run.calls("connect") == []


def test_foreground_reads_the_resumed_package() -> None:
    device, _ = android(phone(fronts=["org.example.other"]))
    assert device.foreground("192.0.2.10:40001") == "org.example.other"
    gone, _ = android(phone(fail=["shell dumpsys activity activities"]))
    assert gone.foreground("192.0.2.10:40001") is None


def test_the_ask_says_what_is_missing() -> None:
    device, _ = android(phone())
    assert device.asks("adb", State(False)) == "wireless debugging"
    assert device.asks("screen", State(False)) == "wireless debugging and the screen unlocked"
    assert device.asks("screen", State(True, "s")) == "the screen unlocked"


REAL_WINDOW = """WINDOW MANAGER POLICY STATE
    mDreamingLockscreen=false
    KeyguardServiceDelegate
      showing=false
    isKeyguardShowing=false
"""
"""The lock markers of the real phone's ``dumpsys window``, and nothing else of it."""


def test_the_real_phone_dump_reads_unlocked() -> None:
    """Control for the two rules below: the markers a real phone prints, all ``false``."""
    assert unlocked(REAL_WINDOW) is True
    assert (
        unlocked(REAL_WINDOW.replace("isKeyguardShowing=false", "isKeyguardShowing=true")) is False
    )


def test_any_lock_marker_is_locked() -> None:
    """Rule: one ``true`` is locked, whatever else says ``false``. Measured: a dump with only
    ``KeyguardServiceDelegate showing=true secure=true`` read as unlocked."""
    assert unlocked("    KeyguardServiceDelegate showing=true secure=true\n") is False
    assert unlocked("    KeyguardServiceDelegate\n      showing=true\n") is False
    assert unlocked("mDreamingLockscreen=false\nmShowingLockscreen=true\n") is False


def test_a_dump_with_no_known_marker_is_unknown_not_unlocked() -> None:
    """Rule: unlocked needs a positive signal. An unknown format is ``None``, never ready."""
    assert unlocked("WINDOW MANAGER\n  mSomethingNew=true\n") is None
    device, _ = android(phone(fail=[]))
    assert device.probe().unlocked is True  # the fake prints mShowingLockscreen=false


REAL_ACTIVITIES = """ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)
Display #0 (activities from top to bottom):
  * Task{9f3c0d1 #37467 type=standard A=10280:org.example.app U=0 visible=true visibleRequested=true mode=fullscreen bound=Rect(0, 0 - 1080, 2388) translucent=false sz=1 embedded=false}
    mLastPausedActivity: ActivityRecord{9f32031 u0 org.example.app/.MainActivity} mVisible=false mOccludesParent=true t37467 mode=fullscreen boundsRect(0, 0 - 1080, 2388)}
    topResumedActivity=ActivityRecord{9f32031 u0 org.example.app/.MainActivity} mVisible=false mOccludesParent=true t37467 mode=fullscreen boundsRect(0, 0 - 1080, 2388)}
    * Hist  #0: ActivityRecord{9f32031 u0 org.example.app/.MainActivity} mVisible=false mOccludesParent=true t37467 mode=fullscreen boundsRect(0, 0 - 1080, 2388)}
  * Task{4e1a2b3 #1 type=home ?? U=0 visible=false visibleRequested=false mode=fullscreen bound=Rect(0, 0 - 1080, 2388) translucent=true sz=1 embedded=false}
    * Task{77ab001 #6 type=home A=10087:org.example.launcher U=0 rootTaskId=1 visible=false visibleRequested=false mode=fullscreen bound=Rect(0, 0 - 1080, 2388) translucent=true sz=1 embedded=false}
      mLastPausedActivity: ActivityRecord{5d0e9a1 u0 org.example.launcher/.Launcher} mVisible=false mOccludesParent=true t6 mode=fullscreen boundsRect(0, 0 - 1080, 2388)}
  * Task{c0ffee1 #37463 type=standard A=10198:org.example.chat U=0 visible=false visibleRequested=false mode=fullscreen bound=Rect(0, 0 - 1080, 2388) translucent=true sz=1 embedded=false}

  Resumed activities in task display areas (from top to bottom):
    ResumedActivity: ActivityRecord{9f32031 u0 org.example.app/.MainActivity} mVisible=false mOccludesParent=true t37467 mode=fullscreen boundsRect(0, 0 - 1080, 2388)}
"""  # noqa: E501
"""The real phone's layout, measured read-only with packages and hashes replaced: one visible
fullscreen task holding the resumed app, every other task ``visible=false``."""


def test_the_real_phone_shape_has_one_app_in_front() -> None:
    """Control for every refusal below: the shape a real phone prints is accepted."""
    assert resumed(REAL_ACTIVITIES) == "org.example.app"
    assert resumed(activities("org.example.app")) == "org.example.app"


def test_a_package_or_class_named_like_a_task_id_is_still_accepted() -> None:
    """The task id is the last ``t<digits>`` on the line, not one inside the component."""
    for package, cls in (("com.t1.client", ".Main"), ("com.app", ".t2")):
        line = REAL_ACTIVITIES.replace("org.example.app/.MainActivity", f"{package}/{cls}")
        assert resumed(line.replace("org.example.app", package)) == package


def test_a_picture_in_picture_window_is_refused() -> None:
    """Rule: a pinned task refuses, whatever else. Measured: its activity is *paused*, not
    resumed, and ``mode=pinned`` is on the Task header only, so a check of resumed lines
    alone let a shot of the app capture the video playing over it."""
    pip = task(900, "org.example.video", mode="pinned", state="paused")
    assert resumed(activities("org.example.app", extra=[pip])) is None
    hidden = task(900, "org.example.video", mode="pinned", visible=False, state="paused")
    assert resumed(activities("org.example.app", extra=[hidden])) is None


def test_another_visible_task_is_refused() -> None:
    """Rule: anything else visible shares the display: a freeform window, a translucent app
    over this one. A header that does not say ``visible=`` counts as visible."""
    for mode in ("freeform", "multi-window", "fullscreen"):
        other = task(901, "org.example.chat", mode=mode)
        assert resumed(activities("org.example.app", extra=[other])) is None, mode
    hidden = task(901, "org.example.chat", visible=False)
    assert resumed(activities("org.example.app", extra=[hidden])) == "org.example.app"
    unsure = REAL_ACTIVITIES.replace(
        "#37463 type=standard A=10198:org.example.chat U=0 visible=false ",
        "#37463 type=standard A=10198:org.example.chat U=0 ",
    )  # noqa: E501
    assert resumed(unsure) is None


def test_the_app_task_must_be_fullscreen_and_known() -> None:
    """Rule: the resumed app's own task header must say ``mode=fullscreen``; with no task
    headers at all nothing can be checked, so nothing is in front."""
    assert resumed(activities("org.example.app", mode="multi-window")) is None
    assert (
        resumed(
            REAL_ACTIVITIES.replace(
                "visibleRequested=true mode=fullscreen", "visibleRequested=true mode=freeform", 1
            )
        )
        is None
    )  # noqa: E501
    no_headers = "\n".join(line for line in REAL_ACTIVITIES.splitlines() if "* Task{" not in line)
    assert resumed(no_headers) is None


def test_a_root_task_around_the_app_task_is_allowed() -> None:
    """Control: Android nests a leaf task in a root task; both are visible, one app."""
    nested = REAL_ACTIVITIES.replace(
        "  * Task{9f3c0d1 #37467",
        "  * Task{1111111 #37400 type=standard ?? U=0 visible=true mode=fullscreen}\n"
        "    * Task{9f3c0d1 #37467 rootTaskId=37400",
    )
    assert resumed(nested) == "org.example.app"


def test_split_screen_has_no_single_foreground() -> None:
    """Rule: screencap takes the whole display. Two resumed activities (split screen) let a
    shot for one app capture the other, so neither is "in front"."""
    assert resumed(activities("org.example.app+org.example.chat")) is None
    assert resumed("  ResumedActivity: something unparseable\n") is None
