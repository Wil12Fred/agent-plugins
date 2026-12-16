"""The three watchers — ``need``, ``watch``, ``shot`` — over the two ports.

Nothing here knows adb or KDE Connect. Time is injected (``clock``, ``sleep``) so a test runs
an hour of reminders in a millisecond.
"""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from notifiers import Notifier
from opscore.errors import ApiError, BridgeError, GuardError, NotFoundError

from device_watch.ports import Device, Need, State

PNG = b"\x89PNG\r\n\x1a\n"

Say = Callable[[str, str], None]
"""``say(kind, text)``: ``kind`` is ``line`` (progress) or ``warn`` (a push that failed)."""


class GaveUp(BridgeError):
    """``need`` waited ``timeout_seconds`` and the device never became ready."""

    exit_code = 8


@dataclass(frozen=True)
class Timing:
    poll: float = 3.0
    remind: float = 600.0
    timeout: float = 3600.0


def observe(device: Device, notifier: Notifier | None) -> State:
    """The device's state, with whether a push could reach its owner now."""
    state = device.probe()
    if notifier is None:
        return replace(state, notifier=None, notifier_kind="")
    return replace(state, notifier=notifier.reachable(), notifier_kind=notifier.kind)


def ask_text(device: Device, need: Need, state: State, reason: str, prefix: str) -> str:
    head = f"{prefix} needs" if prefix else "Needed:"
    return f"{head} {device.asks(need, state)}: {reason}"


def _push(notifier: Notifier, text: str, dry_run: bool, say: Say) -> bool:
    if dry_run:
        say("line", f"[dry run] would push: {text}")
        return True
    why = notifier.send(text)
    if why:
        say("warn", f"not pushed ({why}): {text}")
        return False
    say("line", f"pushed: {text}")
    return True


def need(
    device: Device,
    notifier: Notifier,
    what: Need,
    reason: str,
    *,
    prefix: str = "",
    timing: Timing = Timing(),  # noqa: B008 - frozen, never mutated
    dry_run: bool = False,
    say: Say,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Return once ``what`` is met; push only while it is not. Raises :class:`GaveUp`."""
    if not reason.strip():
        raise ValueError("a reason is required: it is what the push says")
    state = device.probe()
    if state.satisfies(what):
        say("line", state.summary())
        return {"need": what, "ready": True, "waited_seconds": 0, "pushes": 0, **state.as_dict()}
    started = last_push = clock()
    pushes = int(_push(notifier, ask_text(device, what, state, reason, prefix), dry_run, say))
    say("line", f"waiting: {state.summary()}")
    shown = state.summary()
    while True:
        sleep(timing.poll)
        state = device.probe()
        if state.summary() != shown:
            shown = state.summary()
            say("line", shown)
        now = clock()
        if state.satisfies(what):
            say("line", "ready")
            waited = round(now - started, 1)
            return {
                "need": what,
                "ready": True,
                "waited_seconds": waited,
                "pushes": pushes,
                **state.as_dict(),
            }
        if now - started >= timing.timeout:
            raise GaveUp(
                f"gave up after {timing.timeout:g}s: {shown}",
                detail=f"{what} was never met; {pushes} push(es) "
                + ("shown, none sent (dry run)" if dry_run else "sent"),
            )
        if now - last_push >= timing.remind:
            text = ask_text(device, what, state, reason, prefix) + " (reminder)"
            pushes += int(_push(notifier, text, dry_run, say))
            last_push = now


def watch(
    device: Device,
    notifier: Notifier | None,
    emit: Callable[[State], None],
    *,
    poll: float = 3.0,
    count: int = 0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Emit the state now and again at every change; stop after ``count`` (0 = never).

    The state carries no foreground app: which app the owner is using is not ours to stream.
    """
    shown: State | None = None
    emitted = 0
    while True:
        state = observe(device, notifier)
        if state != shown:
            emit(state)
            shown = state
            emitted += 1
            if count and emitted >= count:
                return emitted
        sleep(poll)


def require_package(package: str) -> None:
    """No package configured or given is a refusal (exit 5), never "any app"."""
    if not package.strip():
        raise GuardError(
            "refused: no package is allowed for screenshots",
            detail="pass --package, or set DEVICE_WATCH_SHOT_PACKAGE",
        )


def shot(device: Device, package: str, target: Path) -> Path:
    """Capture the screen to ``target`` only while ``package`` is in front, before and after.

    The refusals never say which app *was* in front: that is the private part.
    """
    require_package(package)
    state = device.probe()
    if not state.satisfies("screen"):
        raise NotFoundError(f"the screen is not available: {state.summary()}")
    if device.foreground(state.serial) != package:
        raise GuardError(f"refused: {package} is not in front; nothing was captured")
    data = device.screenshot(state.serial)
    if device.foreground(state.serial) != package:
        raise GuardError(f"refused: {package} left the front during the capture; discarded")
    if not data.startswith(PNG):
        raise ApiError("the capture returned no image; nothing was written")
    target = target.expanduser().resolve()
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".device-watch-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target
