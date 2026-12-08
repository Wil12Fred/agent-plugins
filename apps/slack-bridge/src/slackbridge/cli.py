"""The ``slack-bridge`` entry point, and ``slackbridge``, its old name for one release.

The command itself is :mod:`slackbridge.cli_app`.

Importing nothing is the point. After an update the code may be new and the environment old (an
editable checkout whose ``uv sync`` was forgotten), and then the first import of a package that
is not installed yet is a traceback in a service's log. It is a message instead.
"""

from __future__ import annotations

import json
import sys
from typing import Any

OURS = {"opscore", "agent_sessions", "slackbridge"}
EXIT_CONFIG = 2


def __getattr__(name: str) -> Any:
    if name == "app":
        from slackbridge.cli_app import app

        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _refuse(missing: str) -> None:
    message = f"{missing} is not installed in this environment"
    detail = "the code was updated and the environment was not: run `uv sync --all-packages`"
    if "--json" in sys.argv[1:]:
        out = {"ok": False, "command": "", "error": "ConfigError"}
        print(json.dumps({**out, "message": message, "detail": detail}))
    print(f"error {message}: {detail}", file=sys.stderr)
    raise SystemExit(EXIT_CONFIG)


def main() -> None:
    """Console-script entry point. See :mod:`opscore.cli`."""
    try:
        from opscore.cli import run

        from slackbridge.cli_app import app
    except ImportError as exc:
        # Also a name a package does not have yet: the same cause, one step later.
        name = (exc.name or "").split(".")[0]
        if name not in OURS:
            raise
        _refuse(exc.name or name)
    run(app)
