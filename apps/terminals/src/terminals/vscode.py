"""VS Code integrated terminals, reached through the terminal-bridge extension.

The OS exposes no handle for an integrated terminal tab, so the extension watches an inbox
file and types into the tab whose process it matches by pid.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from terminals.process import comm
from terminals.submit import Unsent

# Where the extension reads. An unset or empty CLAUDE_HOME means ~/.claude; ``Path("")`` is
# the working directory, and the inbox was once written there.
INBOX = (
    Path(os.environ["CLAUDE_HOME"]) if os.environ.get("CLAUDE_HOME") else Path.home() / ".claude"
) / "vscode-inbox.jsonl"


def write(payload: dict[str, Any]) -> None:
    INBOX.parent.mkdir(parents=True, exist_ok=True)
    with INBOX.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\n")


@dataclass(frozen=True)
class VSCode:
    name: str = "vscode"

    def find(self, pid: int, family: set[int]) -> int | None:
        """The process itself: the extension matches the tab by that pid."""
        return pid if "code" in {comm(p) for p in family} else None

    def describe(self, target: int) -> str:
        return f"vscode bridge -> {INBOX} (extension matches the tab by pid)"

    def send(self, target: int, message: str, unsent: Unsent | None) -> tuple[bool, str]:
        write({"claude_pid": target, "text": message})
        return True, "vscode:bridge (needs the claude-terminal-bridge extension + window reloaded)"

    def interrupt(self, target: int) -> str:
        write({"claude_pid": target, "interrupt": True})
        return "vscode:bridge (ESC; needs the updated bridge extension + window reloaded)"


def running() -> bool:
    try:
        return (
            subprocess.run(
                ["pgrep", "-f", "/usr/share/code/code"], capture_output=True, check=False
            ).returncode
            == 0
        )
    except OSError:
        return False


def open_tab(command: str, cwd: Path, name: str) -> None:
    write({"new_terminal": True, "name": name, "cwd": str(cwd), "text": command})
