"""SessionStart hook: inject the project's agent registry, if it has one.

Run with the machine's own `python3`, not through `uvx`: a session start must
not wait for a virtualenv to build, and `agentctl.registry` imports nothing
outside the standard library for exactly this reason. Exits 0 whatever happens.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

try:
    from agentctl.registry import run_hook
except Exception as exc:  # noqa: BLE001 - an old python3 must not block a session
    sys.stderr.write(f"agent registry hook skipped: {type(exc).__name__}: {exc}\n")
    sys.exit(0)

sys.exit(run_hook())
