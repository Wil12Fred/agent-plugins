"""The two ports: a device to probe and a notifier to push through.

A second device kind or a second notifier is one class satisfying one of these protocols
structurally; nothing here needs to import it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol

Need = Literal["adb", "screen"]
NEEDS: tuple[Need, ...] = ("adb", "screen")


@dataclass(frozen=True)
class State:
    """What is true of the device now. ``None`` is "unknown": the device did not answer."""

    connected: bool
    serial: str = ""
    wireless_debugging: bool | None = None
    screen_on: bool | None = None
    unlocked: bool | None = None
    notifier: bool | None = None
    """Whether a push can arrive; ``None`` when unknown or no notifier is configured."""
    notifier_kind: str = ""
    """The configured notifier (``kdeconnect``, ``command``, ``none``); "" when unset."""

    def satisfies(self, need: Need) -> bool:
        if need == "adb":
            return self.connected
        return self.connected and self.screen_on is True and self.unlocked is True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        """One line for a person, stable enough to compare between polls."""
        if not self.connected:
            return "adb: not connected (wireless debugging off or device away)"
        return ", ".join(
            [
                f"adb: {self.serial}",
                _word(self.wireless_debugging, "wireless debugging", "on", "off"),
                _word(self.screen_on, "screen", "on", "off"),
                _word(self.unlocked, "lock", "unlocked", "locked"),
            ]
        )

    def notifier_summary(self) -> str:
        if not self.notifier_kind:
            return "notifier: not configured (pushes are not sent)"
        if self.notifier_kind == "none":
            return "notifier: none (pushes are not sent)"
        if self.notifier is None:
            return f"notifier: {self.notifier_kind} (reachability unknown)"
        if self.notifier:
            return f"notifier: {self.notifier_kind}, reachable"
        return f"notifier: {self.notifier_kind}, not reachable (pushes cannot arrive)"


def _word(value: bool | None, what: str, yes: str, no: str) -> str:
    if value is None:
        return f"{what} unknown"
    if what == "lock":
        return yes if value else no
    return f"{what} {yes if value else no}"


class Device(Protocol):
    """A device an agent needs. Every method is read-only on the device."""

    @property
    def kind(self) -> str: ...

    def probe(self) -> State:
        """The device's state. Never raises for an absent device: ``connected=False``."""
        ...

    def foreground(self, serial: str) -> str | None:
        """The package (or app id) in front, or ``None`` when it cannot be read."""
        ...

    def screenshot(self, serial: str) -> bytes:
        """The screen as PNG bytes. Callers check :meth:`foreground` around it."""
        ...

    def asks(self, need: Need, state: State) -> str:
        """What the owner has to do for ``need``, as a push says it."""
        ...


class Notifier(Protocol):
    """Somewhere a short message reaches the device's owner."""

    @property
    def kind(self) -> str: ...

    def reachable(self) -> bool | None:
        """Whether a push can arrive now; ``None`` when this notifier cannot tell."""
        ...

    def send(self, text: str) -> str:
        """Push ``text``. Returns "" when sent, else why not. Never raises for delivery."""
        ...
