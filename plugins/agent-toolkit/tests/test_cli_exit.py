"""The console script must exit with the code a command documents.

`CliRunner` runs the app in standalone mode, so it sees a `typer.Exit(7)` as
exit 7. The real entry point runs with `standalone_mode=False`, where Click
returns that code instead of exiting with it — and `main()` once dropped it, so
every "exits 7 when anything is undeclared" was exit 0 from a shell while every
test stayed green. These tests run `main()` in a real process for that reason.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def _agentctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", "from agentctl.cli import main; main()", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_a_findings_exit_reaches_the_shell(tmp_path: Path) -> None:
    """Rule: `strays` documents exit 7 for an undeclared script; the process must exit 7."""
    (tmp_path / "src").mkdir()
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "one-off.sh").write_text("echo hi\n")
    done = _agentctl("strays", str(tmp_path))
    assert done.returncode == 7, done.stdout + done.stderr


def test_a_clean_run_still_exits_zero(tmp_path: Path) -> None:
    """Rule (control): propagating codes must not turn a clean result into a failure."""
    (tmp_path / "src").mkdir()
    done = _agentctl("strays", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
