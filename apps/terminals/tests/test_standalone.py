"""The package on its own: a clean venv with nothing of ours but opscore."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

APPS = Path(__file__).parents[2]
SIBLINGS = ("claude_sessions", "codex_sessions", "slackbridge", "agent_sessions")


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path_factory.mktemp("alone") / "venv"
    subprocess.run([uv, "venv", "-q", str(target)], check=True)
    python = target / "bin" / "python"
    paths = [str(APPS / "opscore"), str(APPS / "terminals")]
    subprocess.run([uv, "pip", "install", "-q", "--python", str(python), *paths], check=True)
    return target


def call(venv: Path, home: Path, *argv: str) -> tuple[int, dict[str, object]]:
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    done = subprocess.run(
        [str(venv / "bin" / "terminals"), "--json", *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=home,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def test_it_works_with_no_sibling_installed(venv: Path, tmp_path: Path) -> None:
    """Rule: the product does its job alone. Control: the package itself is importable."""
    probe = "import sys, importlib.util as u; print([n for n in sys.argv[1:] if u.find_spec(n)])"
    found = subprocess.run(
        [str(venv / "bin" / "python"), "-c", probe, "terminals", *SIBLINGS],
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout.strip() == "['terminals']"
    code, out = call(venv, tmp_path, "hosts")
    assert code == 0 and [r["name"] for r in out["data"]] == ["tmux", "konsole", "vscode"]  # type: ignore[attr-defined]
    assert call(venv, tmp_path, "config", "show")[0] == 0
    assert call(venv, tmp_path, "open", "true", "--cwd", "/")[0] == 5  # refused, unconfirmed
    assert call(venv, tmp_path, "open", "true", "--cwd", "/", "--dry-run")[0] == 0


def test_a_process_is_located_or_said_not_to_be(venv: Path, tmp_path: Path) -> None:
    """Rule: reads only. Process 1 is in no terminal."""
    code, out = call(venv, tmp_path, "locate", "1")
    assert (code, out["error"]) == (4, "NotFoundError")


def test_an_installed_package_adds_a_host(venv: Path, tmp_path: Path) -> None:
    """Rule: the `terminals.hosts` entry point is real, not only a patched lookup."""
    package = tmp_path / "plugin"
    package.mkdir()
    (package / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "extra-host"\nversion = "0"\n'
        '[project.entry-points."terminals.hosts"]\nextra = "extra_host:HOST"\n'
    )
    (package / "extra_host.py").write_text(
        "class H:\n"
        "    name = 'extra'\n"
        "    def find(self, pid, family): return 'here'\n"
        "    def describe(self, t): return 'extra:' + t\n"
        "    def send(self, t, m, u): return True, 'extra'\n"
        "    def interrupt(self, t): return 'extra'\n"
        "HOST = H()\n"
    )
    uv = shutil.which("uv") or "uv"
    python = str(venv / "bin" / "python")
    subprocess.run([uv, "pip", "install", "-q", "--python", python, str(package)], check=True)
    _, out = call(venv, tmp_path, "--hosts", "extra", "locate", "1")
    assert out["data"] == {"pid": 1, "host": "extra", "route": "extra:here"}
