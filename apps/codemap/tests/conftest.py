"""Shared fixtures: the two invented apps, a scanner for apps written inline, and the CLI."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from codemap import cli
from codemap.model import App

FIXTURES = Path(__file__).parent / "fixtures"
EXPRESS = FIXTURES / "express-shop"
NEST = FIXTURES / "nest-orders"

Scan = Callable[..., dict[str, Any]]


@pytest.fixture(scope="session")
def express() -> dict[str, Any]:
    return App.scan(EXPRESS).model()


@pytest.fixture(scope="session")
def nest() -> dict[str, Any]:
    return App.scan(NEST).model()


@pytest.fixture
def scan(tmp_path: Path) -> Scan:
    """Write ``files`` (path -> source) as a new app and return its model."""
    made = []

    def make(files: dict[str, str], depth: int = 6) -> dict[str, Any]:
        made.append(1)
        root = tmp_path / f"app{len(made)}"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return App.scan(root).model(depth)

    return make


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    """``codemap <args>`` as its console script runs it: exit code, stdout, stderr."""
    from opscore.cli import run as shared
    from opscore.output import Output, set_output

    def call(*args: str) -> tuple[int, str, str]:
        set_output(Output())
        monkeypatch.setattr("sys.stdin", io.StringIO(""))
        with pytest.raises(SystemExit) as done:
            shared(cli.app, list(args))
        out = capsys.readouterr()
        return int(done.value.code or 0), out.out, out.err

    return call


def envelope(out: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(out.strip().splitlines()[-1])
    return result


def effects(model: dict[str, Any], kind: str | None = None) -> list[tuple[str, str, str]]:
    """Every (kind, target, access) the map holds, as edges."""
    found = {
        (e["to"].split(":", 1)[0], e["to"].split(":", 1)[1], e["access"]) for e in model["edges"]
    }
    return sorted(f for f in found if kind is None or f[0] == kind)


def flow(model: dict[str, Any], route: str) -> dict[str, Any]:
    found: dict[str, Any] = next(f for f in model["flows"] if f["route"] == route)
    return found
