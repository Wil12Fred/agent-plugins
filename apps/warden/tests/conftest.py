"""Fakes for the machine, and a config of invented services."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from warden import config
from warden.machine import Done, Host

CONFIG = """
[[checkouts]]
name = "quill"
path = "{root}/quill"
sync = [["git", "pull", "--ff-only"]]
restart = ["front"]
timer = "quill-pull.timer"

[[services]]
name = "quill-api"
unit = "quill-api.service"
checkout = "quill"
health = "http://127.0.0.1:1/api/health"
health_timeout = 3
idle = "http://127.0.0.1:1/api/idle"
idle_timeout = 5
before = [["make", "migrate"], ["make", "assets"]]

[[services]]
name = "quill-chat"
unit = "quill-chat.service"
checkout = "quill"
health = "http://127.0.0.1:1/chat/health"
health_timeout = 3

[[services]]
name = "lantern"
unit = "lantern.service"

[[groups]]
name = "front"
services = ["quill-api", "quill-chat"]

[heavy]
slots = 2
max_load = 20
min_mem_gb = 5
min_tmp_gb = 3
nice = 10
interval = 1

[heavy.sides]
north = 1

[ports]
range = [{low}, {high}]
"""


@dataclass
class FakeRunner:
    """Records every program run and every URL asked; answers from tables."""

    calls: list[tuple[str, ...]] = field(default_factory=list)
    codes: dict[tuple[str, ...], int] = field(default_factory=dict)
    outputs: dict[tuple[str, ...], str] = field(default_factory=dict)
    urls: dict[str, Callable[[], tuple[int, str] | None]] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)

    def run(self, argv: Sequence[str], *, cwd: str | None = None, timeout: float = 120) -> Done:
        key = tuple(argv)
        self.calls.append(key)
        if key[:2] == ("journalctl", "--user"):
            return Done(0, "\n".join(f"{key[3]} line {i}" for i in range(1, 31)))
        return Done(self.codes.get(key, 0), self.outputs.get(key, ""))

    def get(self, url: str, *, timeout: float = 5) -> tuple[int, str] | None:
        self.asked.append(url)
        answer = self.urls.get(url)
        return answer() if answer else None

    def restarts(self) -> list[str]:
        return [c[3] for c in self.calls if c[:3] == ("systemctl", "--user", "restart")]


@dataclass
class FakeMetrics:
    load: float = 1.0
    mem: float = 32.0
    tmp: float = 10.0
    gpu: float | None = None

    def load1(self) -> float:
        return self.load

    def mem_available_gb(self) -> float:
        return self.mem

    def free_gb(self, path: str) -> float:
        return self.tmp

    def gpu_free_gb(self) -> float:
        if self.gpu is None:
            from opscore.errors import ConfigError

            raise ConfigError("nvidia-smi is not installed")
        return self.gpu


@dataclass
class FakeClock:
    """Time moves only when someone sleeps; ``on_sleep`` lets a test change the world then."""

    t: float = 1_800_000_000.0
    slept: float = 0.0
    on_sleep: Callable[[float], None] | None = None

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds
        self.slept += seconds
        if self.on_sleep:
            self.on_sleep(self.slept)


def healthy() -> tuple[int, str]:
    return 200, "ok"


def idle() -> tuple[int, str]:
    return 200, json.dumps({"idle": True, "in_flight": 0, "streams": 0})


@pytest.fixture
def runtime_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    found = tmp_path / "run"
    found.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(found))
    monkeypatch.delenv("WARDEN_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("WARDEN_SIDE", raising=False)
    return found


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "warden.toml"
    target.write_text(CONFIG.format(root=tmp_path, low=PORT_LOW, high=PORT_LOW + 4))
    (tmp_path / "quill").mkdir()
    monkeypatch.setenv("WARDEN_CONFIG", str(target))
    return target


PORT_LOW = 47310


@pytest.fixture
def machine(config_file: Path) -> config.Machine:
    return config.load()


@pytest.fixture
def host() -> Host:
    runner = FakeRunner()
    for path in ("api/health", "chat/health"):
        runner.urls[f"http://127.0.0.1:1/{path}"] = healthy
    runner.urls["http://127.0.0.1:1/api/idle"] = idle
    return Host(runner=runner, metrics=FakeMetrics(), clock=FakeClock())


@pytest.fixture
def cli_run(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, host: Host
) -> Callable[..., tuple[int, dict[str, Any], str]]:
    """``warden --json <args>`` in this process against the fake host: (exit, envelope, stderr)."""
    from opscore.cli import run as shared

    from warden import cli

    monkeypatch.setattr(cli, "host", lambda: host)

    def call(*args: str) -> tuple[int, dict[str, Any], str]:
        with pytest.raises(SystemExit) as exited:
            shared(cli.app, ["--json", *args])
        out, err = capsys.readouterr()
        lines = [line for line in out.splitlines() if line.strip()]
        assert len(lines) == 1, out
        return int(exited.value.code or 0), json.loads(lines[0]), err

    return call


def warden(*args: str, env: dict[str, str], **options: Any) -> subprocess.Popen[str]:
    """The real ``warden`` in a process of its own."""
    return subprocess.Popen(
        [sys.executable, "-m", "warden", *args],
        env={**os.environ, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **options,
    )


def until(check: Callable[[], bool], seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("condition not reached in time")


@pytest.fixture
def procs() -> Iterator[list[subprocess.Popen[str]]]:
    """Processes a test started, killed at its end whatever happened."""
    found: list[subprocess.Popen[str]] = []
    yield found
    for p in found:
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=10)
