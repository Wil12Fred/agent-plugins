"""Checkout sync: it waits for the builds reading the checkout, then restarts what depends on it."""

from __future__ import annotations

import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from conftest import FakeRunner, until, warden
from opscore.errors import GuardError, ValidationError

from warden import leases
from warden.machine import Host

Run = Callable[..., tuple[int, dict[str, Any], str]]


def test_sync_waits_for_a_builds_shared_lease(
    cli_run: Run,
    host: Host,
    runtime_dir: Path,
    config_file: Path,
    tmp_path: Path,
    procs: list[subprocess.Popen[str]],
) -> None:
    """Rule: a sync does not pull while a build holds the checkout shared. The build is a real
    process (``warden lease quill -- …``); the sync gives up after --wait, having pulled
    nothing, and names the build."""
    marker = tmp_path / "building"
    build = warden(
        "lease",
        "quill",
        "--for",
        "build",
        "--",
        sys.executable,
        "-c",
        f"import pathlib,time; pathlib.Path({str(marker)!r}).touch(); time.sleep(60)",
        env={"XDG_RUNTIME_DIR": str(runtime_dir)},
    )
    procs.append(build)
    until(marker.exists)
    code, said, _ = cli_run("sync", "quill", "--for", "s1", "--wait", "1", "--confirm-prod-write")
    assert code == leases.BusyError.exit_code and "build" in said["message"]
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    assert not any(c[0] == "git" and "pull" in c for c in runner.calls)


def test_sync_runs_once_the_build_ends_then_restarts_the_group(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path, tmp_path: Path
) -> None:
    """Control: with the build gone the same sync pulls, then restarts the group it declares,
    in order, while still holding the checkout."""
    root = runtime_dir / "warden"
    build = leases.acquire(root, "quill", leases.Mode.SHARED, who="build")
    threading.Timer(0.5, build.release).start()
    code, said, _ = cli_run("sync", "quill", "--for", "s1", "--confirm-prod-write")
    assert code == 0, said
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    assert ("git", "pull", "--ff-only") in runner.calls
    assert runner.restarts() == ["quill-api.service", "quill-chat.service"]
    assert runner.calls.index(("git", "pull", "--ff-only")) < runner.calls.index(
        ("systemctl", "--user", "restart", "quill-api.service")
    )


def test_a_sync_that_restarts_needs_confirmation(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: a checkout that declares restarts is not pulled without --confirm-prod-write: a
    pull refused afterwards would leave the services running the old code, stale."""
    code, said, _ = cli_run("sync", "quill", "--for", "s1")
    assert code == GuardError.exit_code
    runner = host.runner
    assert isinstance(runner, FakeRunner) and runner.calls == []


def test_a_checkout_without_sync_commands_refuses(
    tmp_path: Path, runtime_dir: Path, monkeypatch: Any, cli_run: Run
) -> None:
    """Rule: there is no default sync command; none declared is a refusal, not a git pull."""
    target = tmp_path / "bare.toml"
    target.write_text(f'[[checkouts]]\nname = "plain"\npath = "{tmp_path}"\n')
    monkeypatch.setenv("WARDEN_CONFIG", str(target))
    code, said, _ = cli_run("sync", "plain", "--for", "s1")
    assert code == ValidationError.exit_code and "no `sync`" in said["message"]
