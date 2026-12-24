"""Konsole tabs, driven over D-Bus (no window focus needed)."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from opscore.errors import ConfigError
from opscore.said import said

from terminals import config
from terminals.submit import Unsent, submit_settle


def qdbus() -> str | None:
    """The qdbus program. A configured one that does not exist is refused, not replaced."""
    wanted = config.current().qdbus
    if not wanted:
        return shutil.which("qdbus6") or shutil.which("qdbus")
    found = shutil.which(wanted)
    if not found:
        raise ConfigError(f"qdbus program {wanted!r} not found", detail="fix TERMINALS_QDBUS")
    return found


def find_tab(family: set[int]) -> tuple[str, str, str] | None:
    """``(qdbus binary, service, session path)`` of the Konsole tab running the session."""
    qbin = qdbus()
    if not qbin:
        return None
    services = [
        s
        for s in subprocess.run([qbin], capture_output=True, text=True, check=False).stdout.split()
        if "org.kde.konsole" in s
    ]
    for service in services:
        listing = subprocess.run(
            [qbin, service], capture_output=True, text=True, check=False
        ).stdout
        for path in (line for line in listing.splitlines() if line.startswith("/Sessions/")):
            pids = []
            for method in ("foregroundProcessId", "processId"):
                value = subprocess.run(
                    [qbin, service, path, f"org.kde.konsole.Session.{method}"],
                    capture_output=True,
                    text=True,
                    check=False,
                ).stdout.strip()
                if value.isdigit():
                    pids.append(int(value))
            if any(pid in family for pid in pids):
                return qbin, service, path
    return None


def _reason(failed: subprocess.CompletedProcess[str]) -> str:
    lines = (failed.stderr or failed.stdout).strip().splitlines()
    return lines[-1] if lines else f"exit {failed.returncode}"


@dataclass(frozen=True)
class Konsole:
    name: str = "konsole"

    def available(self) -> bool:
        return qdbus() is not None

    def find(self, pid: int, family: set[int]) -> tuple[str, str, str] | None:
        return find_tab(family)

    def describe(self, target: tuple[str, str, str]) -> str:
        return f"konsole sendText {target[1]}{target[2]}"

    def send(
        self, target: tuple[str, str, str], message: str, unsent: Unsent | None
    ) -> tuple[bool, str]:
        return self.send_pieces(target, [message], unsent)

    def send_pieces(
        self, target: tuple[str, str, str], pieces: Sequence[str], unsent: Unsent | None
    ) -> tuple[bool, str]:
        qbin, service, path = target
        send = [qbin, service, path, "org.kde.konsole.Session.sendText"]
        message = "".join(pieces)
        for piece in pieces:
            typed = subprocess.run([*send, piece], capture_output=True, text=True, check=False)
            if typed.returncode != 0:
                break
        if typed.returncode != 0:
            # Konsole refuses sendText unless "Enable the security sensitive parts of the
            # DBus API" is on (Settings → Configure Konsole → General). Unchecked, this
            # reported success and the caller waited minutes for an answer that never came.
            return False, said(
                "Konsole refused sendText on {where}: {why}. Turn on Configure Konsole → "
                'General → "Enable the security sensitive parts of the DBus API".',
                "terminals.konsole_refused",
                where=f"{service}{path}",
                why=_reason(typed),
            )
        time.sleep(submit_settle(message))
        subprocess.run([*send, "\r"], check=False)
        if unsent is not None and not self._submitted(target, message, unsent):
            return False, said(
                "the text stayed in the input box of {where}, not submitted",
                "terminals.not_submitted",
                where=f"{service}{path}",
            )
        return True, f"konsole:{service}{path}"

    def _submitted(self, target: tuple[str, str, str], message: str, unsent: Unsent) -> bool:
        """Press Enter again while the text is still waiting in the program's input box.

        A TUI can still be absorbing the paste (an image path in it is loaded as an
        attachment) and drop the Enter: the prompt then sat in the composer as
        "[Pasted Content N chars][Image #1]" (2026-12-02).
        """
        qbin, service, path = target
        now = config.current()
        for _ in range(now.retries):
            time.sleep(now.recheck)
            if not unsent(self.screen(target), message):
                return True
            subprocess.run(
                [qbin, service, path, "org.kde.konsole.Session.sendText", "\r"], check=False
            )
        return not unsent(self.screen(target), message)

    def screen(self, target: tuple[str, str, str]) -> str:
        qbin, service, path = target
        return subprocess.run(
            [qbin, service, path, "org.kde.konsole.Session.getAllDisplayedText", "false"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout

    def interrupt(self, target: tuple[str, str, str]) -> str:
        return f"{self.press(target, chr(27))} (ESC)"

    def press(self, target: tuple[str, str, str], keys: str) -> str:
        qbin, service, path = target
        pressed = subprocess.run(
            [qbin, service, path, "org.kde.konsole.Session.sendText", keys],
            capture_output=True,
            text=True,
            check=False,
        )
        if pressed.returncode != 0:
            raise OSError(f"Konsole refused the key: {_reason(pressed)}")
        return f"konsole:{service}{path}"

    def open(self, command: str, cwd: Path, name: str) -> str:
        open_window(command, cwd)
        return "Konsole"


def open_window(command: str, cwd: Path) -> None:
    """A new Konsole window running ``command``, left at a shell when it ends."""
    shell = ["bash", "-lc", f"{command}; exec bash"]
    subprocess.Popen(
        [config.current().konsole, "--workdir", str(cwd), "-e", *shell],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
