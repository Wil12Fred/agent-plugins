"""Each plan limit read from what its program writes, and each as a sensor."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from opscore.cli import run

from plan_limits import cli, limits

NOW = 1_798_185_000.0


def claude_kept(state: Path, at: float = NOW - 300) -> None:
    folder = state / "plan-limits"
    folder.mkdir(parents=True)
    (folder / "claude.json").write_text(
        json.dumps(
            {
                "rate_limits": {
                    "five_hour": {"used_percentage": 23.5, "resets_at": NOW + 3600},
                    "seven_day": {"used_percentage": 41, "resets_at": NOW + 86400},
                },
                "at": at,
            }
        )
    )


def rollout(home: Path, name: str, events: list[dict[str, object]], mtime: float) -> Path:
    folder = home / "sessions" / "2026" / "12" / "24"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("".join(json.dumps(one) + "\n" for one in events))
    os.utime(path, (mtime, mtime))
    return path


def token_count(stamp: str, five: float, week: float, five_resets: float) -> dict[str, object]:
    """As measured in a rollout of Codex, 2026-12-24."""
    return {
        "timestamp": stamp,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": None,
            "rate_limits": {
                "limit_id": "codex",
                "primary": {"used_percent": five, "window_minutes": 300, "resets_at": five_resets},
                "secondary": {
                    "used_percent": week,
                    "window_minutes": 10080,
                    "resets_at": NOW + 5 * 86400,
                },
                "credits": {"has_credits": False},
            },
        },
    }


def test_claude_windows_and_their_age(tmp_path: Path) -> None:
    """Rule: Claude's two windows, as its status line was given them, and when that was."""
    claude_kept(tmp_path)
    found = limits.claude(tmp_path / "plan-limits" / "claude.json", NOW)
    assert [(one.sensor, one.percent, one.state) for one in found] == [
        ("claude.5h", 23.5, "ok"),
        ("claude.week", 41.0, "ok"),
    ]
    assert found[0].at == NOW - 300
    # Control: none kept, or something else there, is nothing read; not a 0.
    assert limits.claude(tmp_path / "none.json", NOW) == []
    (tmp_path / "bad.json").write_text("{not json")
    assert limits.claude(tmp_path / "bad.json", NOW) == []


def test_a_window_that_reset_since_it_was_read_gives_no_percent(tmp_path: Path) -> None:
    """Rule: a window that began again is at a use not known. Measured: Codex's 5 h window read
    at 1 % had reset hours before the next reading; its old percent would have been shown as now."""
    home = tmp_path / "codex"
    rollout(home, "a.jsonl", [token_count("2026-12-24T17:01:57.939Z", 1.0, 8.0, NOW - 60)], NOW)
    five, week = limits.codex(home, NOW)
    assert (five.sensor, five.percent, five.state) == ("codex.5h", None, "reset")
    assert (week.sensor, week.percent, week.state) == ("codex.week", 8.0, "ok")


def test_codex_is_its_newest_reading_and_a_rollout_without_one_is_passed(tmp_path: Path) -> None:
    """Rule: the last ``rate_limits`` of the newest rollout that has one: a session just begun has
    none yet, and an older event of the same rollout is older use."""
    home = tmp_path / "codex"
    rollout(
        home,
        "old.jsonl",
        [token_count("2026-12-24T10:00:00Z", 50.0, 60.0, NOW + 900)],
        NOW - 3600,
    )
    rollout(
        home,
        "new.jsonl",
        [
            {"timestamp": "2026-12-24T16:00:00Z", "type": "session_meta", "payload": {}},
            token_count("2026-12-24T16:00:00Z", 2.0, 70.0, NOW + 900),
            token_count("2026-12-24T17:00:00Z", 3.0, 71.0, NOW + 900),
        ],
        NOW - 600,
    )
    rollout(home, "begun.jsonl", [{"type": "session_meta", "payload": {}}], NOW)
    five, week = limits.codex(home, NOW)
    assert (five.percent, week.percent) == (3.0, 71.0)
    assert five.at == pytest.approx(1798131600.0)
    assert limits.codex(tmp_path / "nowhere", NOW) == []


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    yield tmp_path


def invoke(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    try:
        run(cli.app, args)
        code = 0
    except SystemExit as ended:
        code = int(ended.code or 0)
    return code, capsys.readouterr().out


def test_a_sensor_is_one_number_and_an_unknown_one_is_not_0(
    homes: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: a monitor's command sensor reads a number alone. One never read, or reset, prints
    nothing and fails, so that it shows as unknown: 0 would read as all of it left."""
    claude_kept(homes / "state", at=1.0)
    (homes / "state" / "plan-limits" / "claude.json").write_text(
        json.dumps(
            {
                "rate_limits": {"seven_day": {"used_percentage": 41, "resets_at": 4e9}},
                "at": 1.0,
            }
        )
    )
    assert invoke(["sensor", "claude.week"], capsys) == (0, "41\n")
    assert invoke(["sensor", "claude.5h"], capsys)[0] == 4
    assert invoke(["sensor", "codex.week"], capsys)[0] == 4
    assert invoke(["sensor", "gemini.week"], capsys)[0] == 7
    code, out = invoke(["--json", "list"], capsys)
    assert code == 0
    assert [one["sensor"] for one in json.loads(out)["data"]] == ["claude.week"]
