"""Each plan limit read from what its program writes, and each as a sensor."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from opscore.cli import run

from plan_limits import cli, limits

NOW = 1_798_185_000.0


USAGE = """You are currently using your subscription to power your Claude Code usage

Current week (all models): 41% used · day 3 of 7 · resets Dec 30, 1am (America/Lima)
Current week (Fable): 0% used · resets Dec 30, 1am (America/Lima)

What's contributing to your usage?
Last 24h · 11667 requests · 9 sessions
  98%  Review sessions active over many hours
"""
"""As ``claude -p /usage`` answered, 2026-12-25 (the percent changed). ``NOW`` is 2026-12-24."""


def fake_claude(folder: Path, answer: object, code: int = 0) -> str:
    """A program that answers like ``claude -p /usage --output-format json``, and says where it
    ran and with what."""
    program = folder / "claude"
    program.write_text(
        "#!/bin/sh\n"
        f'echo "$PWD $*" > {folder / "asked"}\n'
        f"cat <<'EOF'\n{json.dumps(answer)}\nEOF\nexit {code}\n"
    )
    program.chmod(0o755)
    return str(program)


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


def test_claude_is_asked_now_and_its_week_read_from_the_text(tmp_path: Path) -> None:
    """Rule: Claude's limits are asked of Claude Code when wanted, in a folder of its own and
    without a session saved, and nothing is kept. Measured: a file the status line kept read 45 %
    for a week Claude Code itself said was at 1 %."""
    program = fake_claude(tmp_path, {"is_error": False, "num_turns": 0, "result": USAGE})
    found = limits.claude(limits.ask_claude(program), NOW)
    assert [(one.sensor, one.percent, one.state, one.at) for one in found] == [
        ("claude.week", 41.0, "ok", NOW)
    ]
    # 2026-12-30 01:00 in Lima (UTC-5).
    assert found[0].resets_at == datetime(2026, 12, 30, 6, tzinfo=UTC).timestamp()
    ran_in, asked = (tmp_path / "asked").read_text().split(" ", 1)
    assert asked.split() == ["-p", "/usage", "--output-format", "json", "--no-session-persistence"]
    assert ran_in != str(tmp_path) and not Path(ran_in).exists()  # its own folder, removed
    # The 5 h window, when its line is there, comes first; a model's own week is not the plan's.
    session = "Current session: 12% used · resets 3:30pm (America/Lima)\n" + USAGE
    assert [(one.sensor, one.percent) for one in limits.claude(session, NOW)] == [
        ("claude.5h", 12.0),
        ("claude.week", 41.0),
    ]
    # Control: no answer, an error, or text without limits is nothing; not a 0.
    assert limits.ask_claude(str(tmp_path / "nowhere")) is None
    failing = fake_claude(tmp_path, {"is_error": True, "result": USAGE}, code=1)
    assert limits.ask_claude(failing) is None
    assert limits.claude("Estimated cost: $0.0000", NOW) == []
    assert limits.claude(None, NOW) == []


def test_a_reset_without_a_date_or_in_a_zone_not_known(tmp_path: Path) -> None:
    """Rule: a reset that gives only an hour is the next such hour; a zone not known is no time
    rather than one read in another zone."""
    lima = datetime(2026, 12, 24, 15, 0, tzinfo=ZoneInfo("America/Lima")).timestamp()
    later = limits.resets_at("resets 3:30pm (America/Lima)", lima)
    assert later == lima + 1800
    assert limits.resets_at("resets 2pm (America/Lima)", lima) == lima + 23 * 3600
    assert limits.resets_at("resets 2pm (Nowhere/Here)", lima) is None
    assert limits.resets_at("day 3 of 7", lima) is None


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
    monkeypatch.setenv("PLAN_LIMITS_CLAUDE", str(tmp_path / "no-claude"))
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
    homes: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a monitor's command sensor reads a number alone. One never read, or reset, prints
    nothing and fails, so that it shows as unknown: 0 would read as all of it left."""
    assert invoke(["sensor", "claude.week"], capsys)[0] == 4  # no Claude Code: unknown
    monkeypatch.setenv(
        "PLAN_LIMITS_CLAUDE", fake_claude(homes, {"is_error": False, "result": USAGE})
    )
    assert invoke(["sensor", "claude.week"], capsys) == (0, "41\n")
    assert invoke(["sensor", "claude.5h"], capsys)[0] == 4
    assert invoke(["sensor", "codex.week"], capsys)[0] == 4
    assert invoke(["sensor", "gemini.week"], capsys)[0] == 7
    code, out = invoke(["--json", "list"], capsys)
    assert code == 0
    assert [one["sensor"] for one in json.loads(out)["data"]] == ["claude.week"]
