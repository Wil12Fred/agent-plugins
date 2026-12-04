"""The package on its own: a clean venv with nothing of ours but what it depends on."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

APPS = Path(__file__).parents[2]
SIBLINGS = ("claude_sessions", "slackbridge", "agent_sessions")


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path_factory.mktemp("alone") / "venv"
    subprocess.run([uv, "venv", "-q", str(target)], check=True)
    python = target / "bin" / "python"
    paths = [str(APPS / name) for name in ("opscore", "terminals", "codex-sessions")]
    subprocess.run([uv, "pip", "install", "-q", "--python", str(python), *paths], check=True)
    return target


def call(venv: Path, home: Path, *argv: str) -> tuple[int, dict[str, object]]:
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    done = subprocess.run(
        [str(venv / "bin" / "codex-sessions"), "--json", *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=home,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def test_it_works_with_no_sibling_installed(venv: Path, tmp_path: Path) -> None:
    """Rule: the product does its job alone, over a home with one session in it. Control: the
    package itself is importable."""
    probe = "import sys, importlib.util as u; print([n for n in sys.argv[1:] if u.find_spec(n)])"
    found = subprocess.run(
        [str(venv / "bin" / "python"), "-c", probe, "codex_sessions", *SIBLINGS],
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout.strip() == "['codex_sessions']"
    sid = "0a1b2c3d-1111-2222-3333-444455556666"
    home = tmp_path / ".codex" / "sessions"
    home.mkdir(parents=True)
    records = [
        {"type": "session_meta", "payload": {"id": sid, "cwd": str(tmp_path)}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "ask"}},
        {"type": "event_msg", "payload": {"type": "agent_message", "message": "told"}},
    ]
    (home / f"rollout-{sid}.jsonl").write_text("\n".join(map(json.dumps, records)))
    code, out = call(venv, tmp_path, "list")
    assert code == 0 and [r["sid"] for r in out["data"]] == [sid]  # type: ignore[attr-defined]
    code, out = call(venv, tmp_path, "last", sid[:8])
    assert out["data"] == {"sid": sid, "answer": "told"}
    assert call(venv, tmp_path, "last", "ffffffff")[0] == 4
    assert call(venv, tmp_path, "send", sid[:8], "hi")[0] == 5  # refused, unconfirmed
    assert call(venv, tmp_path, "send", sid[:8], "hi", "--dry-run")[0] == 0
    assert call(venv, tmp_path, "config", "show")[0] == 0


def test_a_missing_codex_is_said_not_guessed(venv: Path, tmp_path: Path) -> None:
    code, out = call(venv, tmp_path, "--binary", "codex-that-is-not-there", "health")
    assert code == 2 and not out["ok"]
