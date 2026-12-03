"""Konsole tabs, driven over D-Bus (no window focus needed)."""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from terminals.submit import SUBMIT_RECHECK, SUBMIT_RETRIES, Unsent, submit_settle


def find_tab(family: set[int]) -> tuple[str, str, str] | None:
    """``(qdbus binary, service, session path)`` of the Konsole tab running the session."""
    qbin = shutil.which("qdbus6") or shutil.which("qdbus")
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


@dataclass(frozen=True)
class Konsole:
    name: str = "konsole"

    def find(self, pid: int, family: set[int]) -> tuple[str, str, str] | None:
        return find_tab(family)

    def describe(self, target: tuple[str, str, str]) -> str:
        return f"konsole sendText {target[1]}{target[2]}"

    def send(
        self, target: tuple[str, str, str], message: str, unsent: Unsent | None
    ) -> tuple[bool, str]:
        qbin, service, path = target
        send = [qbin, service, path, "org.kde.konsole.Session.sendText"]
        typed = subprocess.run([*send, message], capture_output=True, text=True, check=False)
        if typed.returncode != 0:
            # Konsole refuses sendText unless "Enable the security sensitive parts of the
            # DBus API" is on (Settings → Configure Konsole → General). Unchecked, this
            # reported success and the caller waited minutes for an answer that never came.
            reason = (typed.stderr or typed.stdout).strip().splitlines()
            return False, (
                f"Konsole rechazó sendText en {service}{path}: "
                f"{reason[-1] if reason else typed.returncode}. Activa en Konsole → Configurar "
                "→ General → «Enable the security sensitive parts of the DBus API»."
            )
        time.sleep(submit_settle(message))
        subprocess.run([*send, "\r"], check=False)
        if unsent is not None and not self._submitted(target, message, unsent):
            return False, f"el texto quedó en el cuadro de entrada de {service}{path} sin enviarse"
        return True, f"konsole:{service}{path}"

    def _submitted(self, target: tuple[str, str, str], message: str, unsent: Unsent) -> bool:
        """Press Enter again while the text is still waiting in the program's input box.

        A TUI can still be absorbing the paste (an image path in it is loaded as an
        attachment) and drop the Enter: the prompt then sat in the composer as
        "[Pasted Content N chars][Image #1]" (2026-12-02).
        """
        qbin, service, path = target
        for _ in range(SUBMIT_RETRIES):
            time.sleep(SUBMIT_RECHECK)
            if not unsent(self._screen(target), message):
                return True
            subprocess.run(
                [qbin, service, path, "org.kde.konsole.Session.sendText", "\r"], check=False
            )
        return not unsent(self._screen(target), message)

    def _screen(self, target: tuple[str, str, str]) -> str:
        qbin, service, path = target
        return subprocess.run(
            [qbin, service, path, "org.kde.konsole.Session.getAllDisplayedText", "false"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout

    def interrupt(self, target: tuple[str, str, str]) -> str:
        qbin, service, path = target
        subprocess.run(
            [qbin, service, path, "org.kde.konsole.Session.sendText", "\x1b"], check=False
        )
        return f"konsole:{service}{path} (ESC)"


def open_window(command: str, cwd: Path) -> None:
    """A new Konsole window running ``command``, left at a shell when it ends."""
    subprocess.Popen(
        ["konsole", "--workdir", str(cwd), "-e", "bash", "-lc", f"{command}; exec bash"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
