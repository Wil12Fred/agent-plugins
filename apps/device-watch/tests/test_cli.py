"""The CLI, through the real runner, against a fake adb and kdeconnect-cli on disk."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fakes import PNG, install, phone, read
from opscore.cli import run
from opscore.output import Output, set_output

from device_watch.cli import app


def call(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    set_output(Output())
    with pytest.raises(SystemExit) as done:
        run(app, list(argv))
    out, err = capsys.readouterr()
    code = done.value.code
    return code if isinstance(code, int) else 1, out, err


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install the fakes over a given state; returns the path of the state file."""

    def make(state: dict[str, Any], **env: str) -> Path:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        adb, kde, path = install(bin_dir, state)
        monkeypatch.setenv("DEVICE_WATCH_ADB", str(adb))
        monkeypatch.setenv("DEVICE_WATCH_KDECONNECT", str(kde))
        monkeypatch.setenv("DEVICE_WATCH_MDNS_CONNECT", "false")
        monkeypatch.setenv("DEVICE_WATCH_POLL_SECONDS", "0.01")
        for key, value in env.items():
            monkeypatch.setenv(f"DEVICE_WATCH_{key}", value)
        return path

    return make


def test_status_json_is_one_envelope(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(), NOTIFIER="kdeconnect")
    code, out, _ = call(capsys, "--json", "status")
    envelope = json.loads(out)
    assert code == 0 and envelope["ok"] and envelope["command"] == "status"
    assert envelope["data"] == {
        "connected": True,
        "serial": "192.0.2.10:40001",
        "wireless_debugging": True,
        "screen_on": True,
        "unlocked": True,
        "notifier": True,
        "notifier_kind": "kdeconnect",
    }


def test_human_lines_are_never_wrapped(
    fake: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: one fact per line whatever the width. Rich wrapped the status at 80 columns, so
    a reader of lines got "adb: …, wireless debugging on," and "screen on, unlocked" apart."""
    monkeypatch.setenv("COLUMNS", "40")
    fake(phone(devices=[["adb-ZZ99-abcdef._adb-tls-connect._tcp", "device"]]))
    code, out, _ = call(capsys, "status")
    assert code == 0 and out.splitlines()[0].endswith("screen on, unlocked")


def test_status_needs_no_notifier(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: reading the state never needs a notifier; only pushing does."""
    fake(phone(devices=[]))
    code, out, _ = call(capsys, "status")
    assert code == 0 and "not connected" in out and "notifier: not configured" in out


def test_a_command_notifier_is_named_not_hidden(
    fake: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: a configured notifier that cannot tell its reachability is still named. It used
    to read "none configured" in ``status`` and vanish from ``watch``."""
    fake(phone(), NOTIFIER="command", NOTIFY_COMMAND="true")
    code, out, _ = call(capsys, "status")
    assert code == 0 and "notifier: command (reachability unknown)" in out
    code, out, _ = call(capsys, "watch", "--count", "1")
    assert code == 0 and out.rstrip().endswith("; notifier: command (reachability unknown)")


def test_need_refuses_an_unset_notifier(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: the notifier is not guessed. The refusal names the variable that fixes it,
    even when the device is ready, so a missing setting does not hide until it matters."""
    fake(phone())
    code, _, err = call(capsys, "need", "adb", "--reason", "install")
    assert code == 2 and "DEVICE_WATCH_NOTIFIER" in err


def test_need_on_a_ready_device_pushes_nothing(
    fake: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    path = fake(phone(), NOTIFIER="kdeconnect")
    code, out, _ = call(capsys, "need", "screen", "--reason", "look at the chat screen")
    assert code == 0 and out.startswith("adb: 192.0.2.10:40001") and read(path)["pushes"] == []


def test_need_pushes_and_gives_up_with_exit_8(
    fake: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    path = fake(phone(devices=[]), NOTIFIER="kdeconnect", PREFIX="Tutor", TIMEOUT_SECONDS="0.05")
    code, out, err = call(capsys, "need", "adb", "--reason", "install build 7")
    assert code == 8 and "gave up" in err
    assert read(path)["pushes"][0] == "Tutor needs wireless debugging: install build 7"


def test_need_dry_run_flag_pushes_nothing(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: ``--dry-run`` and ``DEVICE_WATCH_DRY_RUN`` both stop the push. Control: above."""
    for flag, env in ((["--dry-run"], {}), ([], {"DRY_RUN": "1"})):
        path = fake(phone(devices=[]), NOTIFIER="kdeconnect", TIMEOUT_SECONDS="0.05", **env)
        code, out, _ = call(capsys, "need", "adb", "--reason", "install", *flag)
        assert code == 8 and "[dry run] would push: device-watch needs" in out
        assert read(path)["pushes"] == []


def test_need_rejects_an_unknown_need_and_an_empty_reason(
    fake: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    fake(phone(), NOTIFIER="none")
    assert call(capsys, "need", "wifi", "--reason", "x")[0] == 2
    assert call(capsys, "need", "adb")[0] == 2
    assert call(capsys, "need", "adb", "--reason", "x")[0] == 0


def test_watch_json_writes_json_lines(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """Rule: under --json, ``watch`` is JSON Lines with no envelope; each line parses alone."""
    fake(phone())
    code, out, _ = call(capsys, "--json", "watch", "--count", "1")
    [line] = out.splitlines()
    event = json.loads(line)
    assert code == 0 and event["connected"] is True and "time" in event and "ok" not in event


def test_watch_human_line(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(locked=True))
    code, out, _ = call(capsys, "watch", "--count", "1")
    assert code == 0 and out.rstrip().endswith("wireless debugging on, screen on, locked")


def test_watch_emits_ready_action_once(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(), READY_MESSAGE="check installs; then specs; then worktrees")
    code, out, _ = call(capsys, "watch", "--count", "1")
    assert code == 0 and "action: check installs; then specs; then worktrees" in out


def test_watch_json_attaches_ready_action(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(), READY_MESSAGE="check installs")
    code, out, _ = call(capsys, "--json", "watch", "--count", "1")
    event = json.loads(out)
    assert code == 0 and event["action"] == "check installs"


def test_shot_through_the_cli(
    fake: Any, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Rule: exit 5 and no file for another app; the file for the allowed one (control)."""
    target = tmp_path / "s.png"
    fake(phone(fronts=["org.example.chat"]))
    assert call(capsys, "shot", str(target), "--package", "org.example.app")[0] == 5
    assert not target.exists()
    fake(phone(), SHOT_PACKAGE="org.example.app")
    code, out, _ = call(capsys, "shot", str(target))
    assert code == 0 and target.read_bytes() == PNG and out.strip() == str(target)


def test_shot_without_any_package_is_refused(
    fake: Any, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the package refusal comes first, exit 5, even with no adb at all (was exit 2)."""
    fake(phone())
    assert call(capsys, "shot", str(tmp_path / "s.png"))[0] == 5
    monkeypatch.setenv("DEVICE_WATCH_ADB", "/nonexistent/adb")
    assert call(capsys, "shot", str(tmp_path / "s.png"))[0] == 5
    assert call(capsys, "shot", str(tmp_path / "s.png"), "--package", "org.example.app")[0] == 2


def test_a_missing_adb_names_its_variable(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVICE_WATCH_ADB", "/nonexistent/adb")
    code, _, err = call(capsys, "status")
    assert code == 2 and "DEVICE_WATCH_ADB" in err


def test_config_show_and_example(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(), NOTIFIER="command")
    code, out, _ = call(capsys, "--json", "config", "show")
    rows = {r["key"]: r for r in json.loads(out)["data"]}
    assert code == 0 and rows["notifier"]["source"] == "env DEVICE_WATCH_NOTIFIER"
    assert rows["kde_device"]["value"] is None
    code, out, _ = call(capsys, "config", "example")
    assert code == 0 and "DEVICE_WATCH_SHOT_PACKAGE" in out


def test_a_bad_notifier_value_is_refused(fake: Any, capsys: pytest.CaptureFixture[str]) -> None:
    fake(phone(), NOTIFIER="pager")
    code, _, err = call(capsys, "status")
    assert code == 2 and "notifier" in err


def test_a_command_notifier_needs_its_command(
    fake: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    fake(phone(devices=[]), NOTIFIER="command")
    code, _, err = call(capsys, "need", "adb", "--reason", "x")
    assert code == 2 and "DEVICE_WATCH_NOTIFY_COMMAND" in err
