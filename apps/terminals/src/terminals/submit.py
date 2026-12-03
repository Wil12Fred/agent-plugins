"""When to press Enter after typing a prompt into a TUI."""

from __future__ import annotations

from collections.abc import Callable

SUBMIT_SETTLE_BASE = 0.8
"""Seconds to wait between typing a prompt and pressing Enter."""
SUBMIT_SETTLE_MAX = 3.0
SUBMIT_RETRIES = 4
SUBMIT_RECHECK = 1.5
"""Seconds between checks that the prompt left the composer."""

Unsent = Callable[[str, str], bool]
"""``(screen, message)`` -> the message still sits in the program's input box. Only the
program's own package knows what its input box looks like, so it supplies this."""


def submit_settle(message: str) -> float:
    """How long to let the TUI absorb typed text before Enter is sent.

    Text typed in one burst is detected by some TUIs as a paste: it collapses into
    ``[Pasted Content N chars]`` while the burst is processed, and an Enter that arrives
    inside that window is swallowed — the prompt sat unsent while the caller waited out
    its whole timeout (2026-12-02). Longer text needs a little longer.
    """
    return min(SUBMIT_SETTLE_MAX, SUBMIT_SETTLE_BASE + len(message) / 1000)
