"""``slackbridge remote-control check`` as a process."""

from __future__ import annotations

from pathlib import Path


def test_the_cli_exits_1_when_a_session_is_not_connected(tmp_path: Path) -> None:
    """Rule: the command gates scripts, so "not connected" must be a non-zero exit — the
    first version printed ok=false and still exited 0."""
    import os
    import subprocess
    import sys

    (tmp_path / "sessions").mkdir()
    env = {**os.environ, "CLAUDE_HOME": str(tmp_path), "OPSCORE_ENV_FILE": str(tmp_path / "x")}
    bin_ = Path(sys.executable).parent / "slackbridge"
    done = subprocess.run(
        [str(bin_), "remote-control", "check", "--session", "nobody", "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert '"ok": false' in done.stdout
