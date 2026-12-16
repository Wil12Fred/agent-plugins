"""Where a push goes: KDE Connect, any shell command, nowhere, or a dry run of one of them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from notifiers.runner import Run


class Notifier(Protocol):
    """Somewhere a short message reaches a person."""

    @property
    def kind(self) -> str: ...

    def reachable(self) -> bool | None:
        """Whether a push can arrive now; ``None`` when this notifier cannot tell."""
        ...

    def send(self, text: str, link: str = "") -> str:
        """Push ``text``; ``link`` is what a tap on it opens, where the place can. Returns "" when
        sent, else why not. Never raises for delivery."""
        ...


@dataclass
class KdeConnect:
    """``kdeconnect-cli --device ID --ping-msg TEXT``.

    With no ``device`` id, the one reachable device is used; several are refused rather than
    guessed, because a push to the wrong phone is a push nobody reads.
    """

    program: str
    run: Run
    device: str | None = None
    timeout: float = 10.0
    kind: str = "kdeconnect"
    variable: str = "the KDE Connect device"
    """What to set when several are reachable."""

    def _reachable_ids(self) -> list[str]:
        done = self.run([self.program, "-a", "--id-only"], self.timeout)
        return [line.strip() for line in done.text.splitlines() if line.strip()] if done.ok else []

    def _target(self) -> tuple[str, str]:
        """The device id to push to, or "" and why not."""
        found = self._reachable_ids()
        if self.device:
            if self.device in found:
                return self.device, ""
            return "", "the configured KDE Connect device is not reachable"
        if len(found) == 1:
            return found[0], ""
        if not found:
            return "", "no KDE Connect device is reachable"
        return "", f"several KDE Connect devices are reachable: set {self.variable}"

    def reachable(self) -> bool | None:
        return bool(self._target()[0])

    def send(self, text: str, link: str = "") -> str:
        device, why = self._target()
        if not device:
            return why
        # A link is shown as it is written, with "tap to open", and no text goes beside it: a ping
        # has the text and opens nothing but KDE Connect. So the link has to say what it is about.
        what = ["--share", link] if link else ["--ping-msg", text]
        done = self.run([self.program, "--device", device, *what], self.timeout)
        return "" if done.ok else f"{self.program} exited {done.code}"


@dataclass
class Command:
    """Any shell command; the message is ``$1``, the link ``$2``. ntfy, ``notify-send``, a webhook
    through curl."""

    command: str
    run: Run
    timeout: float = 10.0
    kind: str = "command"

    def reachable(self) -> bool | None:
        return None  # a command cannot say whether its far end is up

    def send(self, text: str, link: str = "") -> str:
        done = self.run(["sh", "-c", self.command, "notifiers", text, link], self.timeout)
        return "" if done.ok else f"the notify command exited {done.code}"


@dataclass
class Silent:
    """``notifier = "none"``: wait without pushing. Chosen explicitly, never by default."""

    kind: str = "none"

    def reachable(self) -> bool | None:
        return None

    def send(self, text: str, link: str = "") -> str:
        return "the notifier is none: not pushed"


@dataclass
class DryRun:
    """Says it would push, pushes nothing. Reachability is still the real notifier's."""

    inner: Notifier

    @property
    def kind(self) -> str:
        return self.inner.kind

    def reachable(self) -> bool | None:
        return self.inner.reachable()

    def send(self, text: str, link: str = "") -> str:
        return ""
