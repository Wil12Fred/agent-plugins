"""VS Code integrated terminals, reached through the terminal-bridge extension.

The OS exposes no handle for an integrated terminal tab, so the extension watches an inbox
file and types into the tab whose process it matches by pid.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opscore.said import Said

from terminals import config
from terminals.legacy import OLD_PID_KEY
from terminals.process import comm
from terminals.submit import Unsent


def __getattr__(name: str) -> Any:
    if name == "INBOX":  # the old constant, now read from the settings on every access
        return config.current().vscode_inbox
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def write(payload: dict[str, Any]) -> None:
    inbox = config.current().vscode_inbox
    inbox.parent.mkdir(parents=True, exist_ok=True)
    with inbox.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\n")


def _for(pid: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {"pid": pid, OLD_PID_KEY: pid, **payload}


@dataclass(frozen=True)
class VSCode:
    name: str = "vscode"

    def available(self) -> bool:
        return running()

    def find(self, pid: int, family: set[int]) -> int | None:
        """The process itself: the extension matches the tab by that pid."""
        names = set(config.current().vscode_names)
        return pid if names & {comm(p) for p in family} else None

    def describe(self, target: int) -> str:
        return f"vscode inbox {config.current().vscode_inbox} (the extension matches the tab)"

    def send(self, target: int, message: str, unsent: Unsent | None) -> tuple[bool, str]:
        return self.send_pieces(target, [message], unsent)

    def send_pieces(
        self, target: int, pieces: Sequence[str], unsent: Unsent | None
    ) -> tuple[bool, str]:
        """``text`` is all of it, for an extension older than ``pieces``."""
        given: dict[str, Any] = {"text": "".join(pieces)}
        if len(pieces) > 1:
            given["pieces"] = list(pieces)
        try:
            write(_for(target, given))
        except OSError as exc:
            return False, f"could not write the VS Code inbox: {exc}"
        return True, "vscode: queued (needs the terminal-bridge extension and a reloaded window)"

    def interrupt(self, target: int) -> str:
        write(_for(target, {"interrupt": True}))
        return "vscode: ESC queued (needs the terminal-bridge extension and a reloaded window)"

    def open(self, command: str, cwd: Path, name: str) -> str:
        open_tab(command, cwd, name)
        return Said("VS Code (new tab)", "terminals.vscode_tab")


def running() -> bool:
    if not shutil.which("pgrep"):
        return False
    pattern = config.current().vscode_process
    found = subprocess.run(["pgrep", "-f", "--", pattern], capture_output=True, check=False)
    return found.returncode == 0


def open_tab(command: str, cwd: Path, name: str) -> None:
    write({"new_terminal": True, "name": name, "cwd": str(cwd), "text": command})
