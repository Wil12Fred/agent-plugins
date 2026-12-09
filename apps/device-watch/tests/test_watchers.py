"""``need``, ``watch`` and ``shot`` over the ports, with fake time."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import PNG, FakeRun, phone
from opscore.errors import ApiError, GuardError, NotFoundError

from device_watch import watchers
from device_watch.android import Android
from device_watch.notifiers import DryRun, KdeConnect
from device_watch.ports import State
from device_watch.watchers import GaveUp, Timing

SERIAL = "192.0.2.10:40001"


class Clock:
    """Fake time: ``sleep`` advances it, and runs ``on_sleep`` so the phone can change."""

    def __init__(self, on_sleep: Any = None) -> None:
        self.now = 0.0
        self.on_sleep = on_sleep
        self.sleeps = 0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep(self.sleeps)


def setup(state: dict[str, Any]) -> tuple[Android, KdeConnect, FakeRun, list[tuple[str, str]]]:
    run = FakeRun(state)
    said: list[tuple[str, str]] = []
    return Android("adb", run, mdns=False), KdeConnect("kdeconnect-cli", run), run, said


def run_need(
    state: dict[str, Any], what: str = "adb", clock: Clock | None = None, **kw: Any
) -> Any:
    device, notifier, run, said = setup(state)
    clock = clock or Clock()
    result = watchers.need(
        device,
        kw.pop("notifier", notifier),
        what,  # type: ignore[arg-type]
        "install build 7",
        prefix="Tutor",
        timing=Timing(poll=1, remind=10, timeout=35),
        say=lambda kind, text: said.append((kind, text)),
        clock=clock,
        sleep=clock.sleep,
        **kw,
    )
    return result, said


# --- need -------------------------------------------------------------------------
def test_a_ready_device_is_never_pushed() -> None:
    """Rule: never push when nothing is needed. Control: the next test, unready, pushes."""
    state = phone()
    result, said = run_need(state, "screen")
    assert result["ready"] and result["pushes"] == 0 and state["pushes"] == []
    assert said == [("line", f"adb: {SERIAL}, wireless debugging on, screen on, unlocked")]


def test_an_unready_device_gets_one_push_then_is_waited_for() -> None:
    """Rule: one push saying what and why; no second push before the reminder interval."""
    state = phone(devices=[])

    def appear(n: int) -> None:
        if n == 3:
            state["devices"].append([SERIAL, "device"])

    result, said = run_need(state, clock=Clock(appear))
    assert state["pushes"] == ["Tutor needs wireless debugging: install build 7"]
    assert result["ready"] and result["waited_seconds"] == 3 and result["pushes"] == 1
    assert ("line", "ready") in said


def test_it_reminds_every_interval_then_gives_up() -> None:
    """Rule: a reminder per ``remind`` seconds, and exit 8 after ``timeout``. The pushes are
    at 0, 10, 20 and 30 s of a 35 s timeout: four, each after the first marked a reminder."""
    state = phone(devices=[])
    with pytest.raises(GaveUp) as caught:
        run_need(state)
    assert caught.value.exit_code == 8
    assert len(state["pushes"]) == 4
    assert all(p.endswith("(reminder)") for p in state["pushes"][1:])


def test_screen_asks_for_the_unlock_only_when_adb_is_there() -> None:
    state = phone(locked=True)

    def unlock(n: int) -> None:
        state["locked"] = False

    run_need(state, "screen", clock=Clock(unlock))
    assert state["pushes"] == ["Tutor needs the screen unlocked: install build 7"]


def test_dry_run_pushes_nothing_and_says_what_it_would() -> None:
    """Rule: a dry run never calls the notifier's send. Control: the tests above push."""
    state = phone(devices=[])
    device, notifier, run, said = setup(state)
    with pytest.raises(GaveUp):
        run_need(state, notifier=DryRun(notifier), dry_run=True)
    assert state["pushes"] == [] and run.calls("--device") == []


def test_a_push_that_fails_is_a_warning_and_the_wait_goes_on() -> None:
    """Rule: an unreachable notifier does not end the wait; it is reported each time."""
    state = phone(devices=[], kde=[])
    device, notifier, _, said = setup(state)
    clock = Clock()
    with pytest.raises(GaveUp) as caught:
        watchers.need(
            device,
            notifier,
            "adb",
            "install build 7",
            timing=Timing(poll=1, remind=10, timeout=35),
            say=lambda kind, text: said.append((kind, text)),
            clock=clock,
            sleep=clock.sleep,
        )
    warnings = [t for k, t in said if k == "warn"]
    assert len(warnings) == 4 and "no KDE Connect device is reachable" in warnings[0]
    assert "0 push(es) sent" in (caught.value.detail or "")


def test_an_empty_reason_is_refused() -> None:
    device, notifier, _, _ = setup(phone())
    with pytest.raises(ValueError):
        watchers.need(device, notifier, "adb", " ", say=lambda k, t: None)


# --- watch ------------------------------------------------------------------------
def test_watch_emits_at_once_and_then_only_on_change() -> None:
    """Rule: one line per change, the first at once. Ten polls over two changes give three."""
    state = phone()
    device, notifier, _, _ = setup(state)
    seen: list[State] = []

    def change(n: int) -> None:
        if n == 3:
            state["locked"] = True
        if n == 7:
            state["devices"] = []

    clock = Clock(change)
    watchers.watch(device, notifier, seen.append, poll=1, count=3, sleep=clock.sleep)
    assert [s.unlocked for s in seen] == [True, False, None]
    assert [s.connected for s in seen] == [True, True, False]
    assert clock.sleeps == 7


def test_watch_carries_no_foreground_app() -> None:
    """Rule: which app the owner is using is private; the stream never reads it."""
    state = phone()
    device, notifier, run, _ = setup(state)
    watchers.watch(device, notifier, lambda s: None, count=1, sleep=lambda s: None)
    assert run.calls("-s", SERIAL, "shell", "dumpsys", "activity") == []
    assert "org.example.app" not in repr(State.__dataclass_fields__)


# --- shot -------------------------------------------------------------------------
def shoot(state: dict[str, Any], tmp_path: Path, package: str = "org.example.app") -> Path:
    device, _, _, _ = setup(state)
    return watchers.shot(device, package, tmp_path / "shot.png")


def test_shot_captures_while_the_package_is_in_front(tmp_path: Path) -> None:
    """Control for every refusal below."""
    assert shoot(phone(), tmp_path).read_bytes() == PNG


def test_shot_refuses_without_a_package(tmp_path: Path) -> None:
    """Rule: no package configured or given is a refusal, never "any app", and it comes
    before the device is asked anything."""
    state = phone()
    with pytest.raises(GuardError) as caught:
        shoot(state, tmp_path, package="")
    assert "DEVICE_WATCH_SHOT_PACKAGE" in (caught.value.detail or "")
    assert state["calls"] == [] and not (tmp_path / "shot.png").exists()


def test_shot_refuses_another_app_in_front_and_never_captures(tmp_path: Path) -> None:
    """Rule: checked before the capture, so the screen of another app is never even read.
    The refusal does not name the app that was in front."""
    state = phone(fronts=["org.example.chat"])
    with pytest.raises(GuardError) as caught:
        shoot(state, tmp_path)
    assert "org.example.chat" not in caught.value.message
    assert not [c for c in state["calls"] if "screencap" in c]
    assert not (tmp_path / "shot.png").exists()


def test_shot_discards_a_capture_when_the_app_left_during_it(tmp_path: Path) -> None:
    """Rule: checked after the capture too; the bytes are dropped and no file appears."""
    state = phone(fronts=["org.example.app", "org.example.chat"])
    with pytest.raises(GuardError):
        shoot(state, tmp_path)
    assert [c for c in state["calls"] if "screencap" in c]
    assert list(tmp_path.iterdir()) == []


def test_shot_needs_the_screen_on_and_unlocked(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError) as caught:
        shoot(phone(locked=True), tmp_path)
    assert caught.value.exit_code == 4


def test_shot_refuses_what_is_not_an_image(tmp_path: Path) -> None:
    with pytest.raises(ApiError):
        shoot(phone(png=""), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_shot_refuses_split_screen_and_never_captures(tmp_path: Path) -> None:
    """Rule: the allowed app beside another one is not "in front": refused before capture."""
    state = phone(fronts=["org.example.app+org.example.chat"])
    with pytest.raises(GuardError):
        shoot(state, tmp_path)
    assert not [c for c in state["calls"] if "screencap" in c]
    assert list(tmp_path.iterdir()) == []


def test_shot_refuses_a_picture_in_picture_window_over_the_app(tmp_path: Path) -> None:
    """Rule: a pinned player over the app is on screen; refused before any capture."""
    from fakes import task

    pip = task(900, "org.example.video", mode="pinned", state="paused")
    state = phone(tasks=[pip])
    with pytest.raises(GuardError):
        shoot(state, tmp_path)
    assert not [c for c in state["calls"] if "screencap" in c]
