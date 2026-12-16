"""The package on its own: a clean venv with opscore, notifiers and nothing else of ours."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fakes import install, phone

pytestmark = pytest.mark.integration

APPS = Path(__file__).parents[2]
NAME = "device-watch"


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path_factory.mktemp("alone") / "venv"
    subprocess.run([uv, "venv", "-q", str(target)], check=True)
    python = target / "bin" / "python"
    paths = [str(APPS / "opscore"), str(APPS / "notifiers"), str(APPS / NAME)]
    subprocess.run([uv, "pip", "install", "-q", "--python", str(python), *paths], check=True)
    return target


def call(venv: Path, home: Path, *argv: str, **env: str) -> tuple[int, Any]:
    done = subprocess.run(
        [str(venv / "bin" / NAME), "--json", *argv],
        capture_output=True,
        text=True,
        env={"HOME": str(home), "PATH": os.environ["PATH"], **env},
        cwd=home,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def test_nothing_else_of_ours_is_installed(venv: Path) -> None:
    """Rule: the product stands alone. Control: the package itself is importable."""
    probe = "import sys, importlib.util as u; print([n for n in sys.argv[1:] if u.find_spec(n)])"
    found = subprocess.run(
        [str(venv / "bin" / "python"), "-c", probe, "device_watch", "terminals", "agent_sessions"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout.strip() == "['device_watch']"


def test_it_works_alone(venv: Path, tmp_path: Path) -> None:
    assert call(venv, tmp_path, "config", "example")[0] == 0
    adb, _, _ = install(tmp_path, phone())
    code, out = call(venv, tmp_path, "status", DEVICE_WATCH_ADB=str(adb))
    assert code == 0 and out["data"]["connected"] is True
