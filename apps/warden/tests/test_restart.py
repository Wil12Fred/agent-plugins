"""Restarts through a fake runner: order, refusals, health, before-commands, idle, dry-run."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeClock, FakeRunner
from opscore.errors import GuardError, ValidationError

from warden import config, runtime, services
from warden.machine import Host

Run = Callable[..., tuple[int, dict[str, Any], str]]


def fake(host: Host) -> FakeRunner:
    assert isinstance(host.runner, FakeRunner)
    return host.runner


def test_a_group_restarts_in_its_order(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: a group's members restart together, in the declared order. The failure this
    replaces: an API and its chat channel restarted out of step answered schema_mismatch."""
    code, said, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    assert code == 0, said
    assert fake(host).restarts() == ["quill-api.service", "quill-chat.service"]
    assert [r["state"] for r in said["data"]["services"]] == ["healthy", "healthy"]


def test_a_lone_group_member_is_refused_naming_its_group(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: restarting one member alone is refused, and the refusal names the group."""
    code, said, _ = cli_run("restart", "quill-chat", "--for", "s1", "--confirm-prod-write")
    assert code == ValidationError.exit_code
    assert "front" in said["message"] and "--only" in said["message"]
    assert fake(host).restarts() == []


def test_only_restarts_one_member_and_a_lone_service_needs_no_flag(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Control: --only restarts the member alone; a service of no group restarts without it."""
    assert cli_run("restart", "quill-chat", "--only", "--for", "s", "--confirm-prod-write")[0] == 0
    assert cli_run("restart", "lantern", "--for", "s", "--confirm-prod-write")[0] == 0
    assert fake(host).restarts() == ["quill-chat.service", "lantern.service"]


def test_before_commands_run_in_order_right_before_their_restart(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path, tmp_path: Path
) -> None:
    """Rule: a member's ``before`` commands run in order, then its restart, then the next
    member: a migration lands before the code that needs it starts."""
    cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    steps = [
        c for c in fake(host).calls if c[0] == "make" or c[:3] == ("systemctl", "--user", "restart")
    ]
    assert steps == [
        ("make", "migrate"),
        ("make", "assets"),
        ("systemctl", "--user", "restart", "quill-api.service"),
        ("systemctl", "--user", "restart", "quill-chat.service"),
    ]


def test_a_failing_before_command_stops_the_group(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: when a before-command fails, that member is not restarted and neither are the
    members after it, and the report names the command and its output."""
    fake(host).codes[("make", "assets")] = 2
    fake(host).outputs[("make", "assets")] = "no rule to make target"
    code, said, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    assert code == services.RestartError.exit_code
    rows = said["data"]["services"]
    assert rows[0]["state"] == "before failed" and rows[0]["command"] == "make assets"
    assert rows[0]["output"] == ["no rule to make target"]
    assert rows[1]["state"] == "not restarted"
    assert fake(host).restarts() == []


def test_an_unhealthy_member_reports_its_journal_and_stops_the_group(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: health is polled up to health_timeout; a member that never answers 2xx is
    reported unhealthy with its last 20 journal lines, and the group stops there."""
    fake(host).urls["http://127.0.0.1:1/api/health"] = lambda: (503, "")
    code, said, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    assert code == services.RestartError.exit_code
    api, chat = said["data"]["services"]
    assert api["state"] == "unhealthy" and "503" in api["detail"]
    assert len(api["journal"]) == 20 and api["journal"][-1] == "quill-api.service line 30"
    assert chat["state"] == "not restarted"
    assert fake(host).restarts() == ["quill-api.service"]
    assert isinstance(host.clock, FakeClock) and host.clock.slept >= 3  # its health_timeout


def test_a_healthy_member_has_no_journal_and_a_service_without_health_says_so(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Control: a 2xx is healthy at once, no journal read; no health URL is reported as such,
    not as healthy."""
    _, said, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    assert all("journal" not in r for r in said["data"]["services"])
    _, said, _ = cli_run("restart", "lantern", "--for", "s1", "--confirm-prod-write")
    assert said["data"]["services"][0]["state"] == "undeclared"
    assert not any(c[0] == "journalctl" for c in fake(host).calls)


def test_dry_run_does_nothing_and_says_everything(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: --dry-run runs no program, asks no URL, takes no lease, and lists every step."""
    code, said, _ = cli_run("restart", "front", "--for", "s1", "--dry-run")
    assert code == 0
    assert fake(host).calls == [] and fake(host).asked == []
    first = said["data"]["would_restart"][0]
    assert first["before"] == ["make migrate", "make assets"]
    assert first["restart"] == "systemctl --user restart quill-api.service"
    assert not (runtime_dir / "warden" / "leases").exists()


def test_an_unconfirmed_restart_is_refused(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: no flags is a refusal, not a rehearsal: restarting touches others' sessions."""
    code, said, _ = cli_run("restart", "front", "--for", "s1")
    assert code == GuardError.exit_code and "--confirm-prod-write" in said["message"]
    assert fake(host).calls == []


def busy() -> tuple[int, str]:
    return 200, json.dumps({"idle": False, "in_flight": 2, "streams": 1})


def test_a_busy_service_is_waited_for_then_refused_without_force(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Rule: a restart waits for idle up to idle_timeout, then refuses having restarted
    nothing; the refusal says what the service reported."""
    fake(host).urls["http://127.0.0.1:1/api/idle"] = busy
    code, said, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    assert code == services.IdleError.exit_code
    assert "in_flight 2" in said["message"] and "streams 1" in said["message"]
    assert fake(host).restarts() == []
    assert isinstance(host.clock, FakeClock) and 5 <= host.clock.slept < 8


def test_force_restarts_a_busy_service(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path
) -> None:
    """Control: --force restarts after the bound, so the refusal above is the bound's doing."""
    fake(host).urls["http://127.0.0.1:1/api/idle"] = busy
    code, _, _ = cli_run("restart", "front", "--for", "s1", "--confirm-prod-write", "--force")
    assert code == 0
    assert fake(host).restarts() == ["quill-api.service", "quill-chat.service"]


@pytest.mark.parametrize(
    ("answer", "idle"),
    [
        ((200, '{"idle": true, "in_flight": 0, "streams": 0}'), True),
        ((200, '{"idle": false, "in_flight": 1, "streams": 0}'), False),
        ((503, '{"idle": true}'), False),
        ((200, "yes"), False),
        (None, False),
    ],
)
def test_the_idle_shape(
    answer: tuple[int, str] | None, idle: bool, machine: config.Machine
) -> None:
    """Rule: only HTTP 200 with ``"idle": true`` is idle; anything else, unparsable or no
    answer included, is busy."""
    runner = FakeRunner(urls={"http://127.0.0.1:1/api/idle": lambda: answer})
    assert services.is_idle(machine.services["quill-api"], Host(runner=runner))[0] is idle


def test_an_idle_command_is_idle_when_it_exits_zero(machine: config.Machine) -> None:
    """Rule: an idle command's exit 0 is idle, any other exit busy."""
    s = services.Service("x", "x.service", idle=("probe",))
    runner = FakeRunner()
    assert services.is_idle(s, Host(runner=runner))[0] is True
    runner.codes[("probe",)] = 1
    assert services.is_idle(s, Host(runner=runner))[0] is False


def test_a_restart_marks_the_checkout_head_it_ran(
    cli_run: Run, host: Host, runtime_dir: Path, config_file: Path, tmp_path: Path
) -> None:
    """Rule: each restart writes a marker with the checkout's HEAD, which status compares."""
    fake(host).outputs[("git", "-C", str(tmp_path / "quill"), "rev-parse", "HEAD")] = "a" * 40
    cli_run("restart", "lantern", "--for", "s1", "--confirm-prod-write")
    cli_run("restart", "front", "--for", "s1", "--confirm-prod-write")
    root = runtime.root()
    assert (runtime.read(services.marker(root, "quill-api")) or {})["head"] == "a" * 40
    assert (runtime.read(services.marker(root, "lantern")) or {})["head"] is None
