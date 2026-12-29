"""``status`` (one envelope, what is stale) and the MCP tools."""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeRunner

from warden import leases, mcp_server, runtime, services
from warden.machine import Host

Run = Callable[..., tuple[int, dict[str, Any], str]]


def unit(runner: FakeRunner, name: str, since: float, active: str = "active") -> None:
    runner.outputs[
        (
            "systemctl",
            "--user",
            "show",
            "-p",
            "ActiveState,SubState,ActiveEnterTimestamp",
            "--timestamp=unix",
            name,
        )
    ] = f"ActiveState={active}\nSubState=running\nActiveEnterTimestamp=@{since:.0f}\n"


def test_status_is_one_envelope_with_every_part(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: `--json status` is one envelope holding leases, heavy, machine, services,
    checkouts, ports, scratch and stale."""
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    unit(runner, "quill-api.service", host.clock.now() - 60)
    runner.outputs[
        (
            "systemctl",
            "--user",
            "list-timers",
            "--all",
            "--no-pager",
            "-o",
            "json",
            "quill-pull.timer",
        )
    ] = json.dumps([{"unit": "quill-pull.timer", "next": 1_800_000_600_000_000}])
    held = leases.acquire(
        runtime.root(), "quill", leases.Mode.SHARED, who="build", clock=host.clock
    )
    try:
        code, said, _ = cli_run("status")
    finally:
        held.release()
    assert code == 0
    data = said["data"]
    assert set(data) == {
        "leases",
        "heavy",
        "machine",
        "services",
        "checkouts",
        "ports",
        "scratch",
        "stale",
    }
    assert data["leases"][0]["who"] == "build" and data["leases"][0]["mode"] == "shared"
    api = next(s for s in data["services"] if s["service"] == "quill-api")
    assert api["active"] == "active" and api["health"] == "healthy"
    assert data["checkouts"][0]["timer_next"] == 1_800_000_600
    assert data["stale"] == []


def test_a_service_whose_checkout_moved_since_it_started_is_stale(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path, tmp_path: Path
) -> None:
    """Rule: a checkout whose HEAD moved after its service started is reported stale; one
    that moved before is not (control: lantern has no checkout, quill-chat started after)."""
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    now = host.clock.now()
    unit(runner, "quill-api.service", now - 600)
    unit(runner, "quill-chat.service", now - 10)
    runner.outputs[
        ("git", "-C", str(tmp_path / "quill"), "reflog", "-1", "--date=unix", "--format=%gd")
    ] = f"HEAD@{{{now - 60:.0f}}}"
    _, said, _ = cli_run("status")
    stale = said["data"]["stale"]
    assert len(stale) == 1 and stale[0].startswith("service quill-api: quill HEAD moved")


def test_a_restart_marker_on_another_head_is_stale(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path, tmp_path: Path
) -> None:
    """Rule: the marker warden writes at each restart is compared with HEAD now."""
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    head = ("git", "-C", str(tmp_path / "quill"), "rev-parse", "HEAD")
    runner.outputs[head] = "b" * 40
    runtime.write(services.marker(runtime.root(), "quill-chat"), {"head": "a" * 40, "at": 0})
    runtime.write(services.marker(runtime.root(), "quill-api"), {"head": "b" * 40, "at": 0})
    _, said, _ = cli_run("status")
    assert said["data"]["stale"] == [
        f"service quill-chat: quill is at {'b' * 12}, it was restarted at {'a' * 12}"
    ]


def test_a_lease_held_over_an_hour_is_stale(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: a lease held more than an hour is reported, naming its holder."""
    held = leases.acquire(
        runtime.root(), "quill", leases.Mode.SHARED, who="old shell", clock=host.clock
    )
    try:
        host.clock.sleep(3601)
        _, said, _ = cli_run("status")
    finally:
        held.release()
    assert said["data"]["stale"][0].startswith("lease quill held 1h00m by old shell")


def tools(answer_host: Host) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    def call(name: str, values: dict[str, Any]) -> dict[str, Any]:
        payload, _ = mcp_server.call(
            name, values, lambda n, v: mcp_server.answer(n, v, answer_host)
        )
        found: dict[str, Any] = json.loads(payload)
        return found

    return call


def test_mcp_restart_refuses_without_confirm(
    host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: warden_restart restarts nothing without confirm: true, the CLI's guard."""
    said = tools(host)("warden_restart", {"target": "front", "who": "s"})
    assert said["ok"] is False and said["error"] == "GuardError"
    said = tools(host)("warden_restart", {"target": "front", "who": "s", "confirm": "yes"})
    assert said["ok"] is False  # only the boolean true confirms
    runner = host.runner
    assert isinstance(runner, FakeRunner) and runner.restarts() == []


def test_mcp_restart_rehearses_and_restarts_when_confirmed(
    host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Control: dry_run rehearses, confirm: true restarts in order."""
    said = tools(host)("warden_restart", {"target": "front", "who": "s", "dry_run": True})
    assert [s["service"] for s in said["data"]["would_restart"]] == ["quill-api", "quill-chat"]
    said = tools(host)("warden_restart", {"target": "front", "who": "s", "confirm": True})
    assert said["ok"] is True
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    assert runner.restarts() == ["quill-api.service", "quill-chat.service"]


def test_mcp_port_needs_a_pid(host: Host, runtime_dir: Path, config_file: Path) -> None:
    """Rule: over MCP the holder pid is required: the host's own would never let go."""
    assert tools(host)("warden_port", {"who": "s"})["ok"] is False
    said = tools(host)("warden_port", {"who": "s", "pid": runtime.me()["pid"]})
    assert said["ok"] is True and len(said["data"]["ports"]) == 1


def test_mcp_offers_four_tools_and_neither_run_nor_lease() -> None:
    """Rule: `run` and `lease` wrap a local command's lifetime and are not tools."""
    assert [t.name for t in mcp_server.TOOLS] == [
        "warden_status",
        "warden_leases",
        "warden_restart",
        "warden_port",
    ]


def test_the_hub_finds_warden_by_its_entry_point() -> None:
    """Rule: installed, warden is an `agent_plugins.mcp` entry point named `warden`, so the
    hub serves it at /warden/mcp; and its builder builds a server."""
    point = next(p for p in entry_points(group="agent_plugins.mcp") if p.name == "warden")
    assert point.value == "warden.mcp_server:hosted"
    assert point.load()() is not None


@pytest.mark.parametrize("args", [["lease", "x", "--for", "t"], ["run", "--for", "t"]])
def test_a_wrapper_without_a_command_refuses(
    cli_run: Run, runtime_dir: Path, config_file: Path, args: list[str]
) -> None:
    """Rule: `lease` and `run` without a command after `--` are usage errors, not no-ops."""
    code, said, _ = cli_run(*args)
    assert code != 0 and said["ok"] is False


def test_a_unit_that_cannot_be_read_says_why(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: systemctl failing (no user bus, say) is reported with its words, and a declared
    health is "not checked", never "undeclared" or "unknown" alone."""
    runner = host.runner
    assert isinstance(runner, FakeRunner)
    key = (
        "systemctl",
        "--user",
        "show",
        "-p",
        "ActiveState,SubState,ActiveEnterTimestamp",
        "--timestamp=unix",
        "quill-api.service",
    )
    runner.codes[key] = 1
    runner.outputs[key] = "Failed to connect to user scope bus"
    _, said, _ = cli_run("status")
    api = next(s for s in said["data"]["services"] if s["service"] == "quill-api")
    assert api["error"] == "Failed to connect to user scope bus"
    assert api["health"] == "not checked: unit unknown"
