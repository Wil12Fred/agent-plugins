"""What a supervised worker is, as its supervisor sees it."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class WorkerSpec(Protocol):
    """Declared by whoever wants a worker: :class:`~claude_sessions.workerspec.ClaudeWorker`,
    or anything of the same shape."""

    @property
    def session(self) -> str: ...
    @property
    def cwd(self) -> Path: ...
    @property
    def permission_mode(self) -> str: ...
    @property
    def settings(self) -> Path | None: ...
    @property
    def plugin_dirs(self) -> tuple[Path, ...]: ...
    def launch_options(self) -> dict[str, str]: ...
    def launch_flags(self) -> list[str]: ...
