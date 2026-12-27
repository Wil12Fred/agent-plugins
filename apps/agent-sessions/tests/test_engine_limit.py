"""Engine limits are evaluated only for a launch and never silently move a live worker."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest
from opscore.errors import ConfigError

from agent_sessions import engine_limit, routes
from agent_sessions.testing import FakeWorker


def profile(limit: int | None = 80, alternative: str = "codex") -> Any:
    return SimpleNamespace(
        engine="claude",
        limit=limit,
        alternative=SimpleNamespace(engine=alternative),
        where="profile agent-sessions",
    )


def result(rows: list[dict[str, Any]], code: int = 0) -> Any:
    return SimpleNamespace(returncode=code, stdout=json.dumps({"data": rows}))


def test_highest_window_at_the_limit_chooses_the_alternative(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the highest fresh window decides, and reaching the limit switches engines."""
    monkeypatch.setattr(
        engine_limit,
        "usage",
        lambda *a, **k: ({"claude": 85.0, "codex": 20.0}, ""),
    )
    found = engine_limit.choices(
        {"agent-sessions": profile()}, ("limits",), now=1001
    )
    assert found["agent-sessions"].engine == "codex"


def test_usage_discards_stale_windows_and_keeps_the_highest_fresh_one() -> None:
    """Rule: a reset/old window cannot lower a fresh window's highest usage."""
    rows = [
        {"engine": "claude", "percent": 99, "at": 0},
        {"engine": "claude", "percent": 72, "at": 1000},
    ]
    found, problem = engine_limit.usage(("limits",), now=1001, run=lambda *a, **k: result(rows))
    assert found == {"claude": 72.0} and problem == ""


def test_usage_refuses_a_failed_or_slow_command() -> None:
    """Rule: a plan command failure or timeout falls back instead of failing the worker launch."""
    failed, _ = engine_limit.usage(
        ("limits",), run=lambda *a, **k: result([], code=2)
    )
    assert failed == {}

    def slow(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("limits", 10)

    timed, reason = engine_limit.usage(("limits",), run=slow)
    assert timed == {} and "unavailable" in reason


def test_unknown_stale_failed_and_slow_limits_keep_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: an untrusted reading never blocks launch and explains the default choice."""
    monkeypatch.setattr(engine_limit, "usage", lambda *a, **k: ({}, "limits unknown or stale"))
    found = engine_limit.choices({"agent-sessions": profile()}, ("limits",), now=1001)
    assert found["agent-sessions"].engine == "claude"
    assert "unknown" in found["agent-sessions"].reason


def test_alternative_at_full_usage_keeps_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: switching to an exhausted alternative is not a fallback; the default starts."""
    monkeypatch.setattr(
        engine_limit,
        "usage",
        lambda *a, **k: ({"claude": 85.0, "codex": 100.0}, ""),
    )
    found = engine_limit.choices({"agent-sessions": profile()}, ("limits",), now=1001)
    assert found["agent-sessions"].engine == "claude"
    assert "also over" in found["agent-sessions"].reason


def test_without_a_limit_nothing_is_planned(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: profiles without ``limit`` keep their existing engine and make no query."""
    monkeypatch.setattr(engine_limit, "usage", lambda *a, **k: pytest.fail("not queried"))
    assert engine_limit.choices({"agent-sessions": profile(None)}, ("limits",)) == {}


@pytest.mark.parametrize(
    "value", [0, 101, True, "80"]
)
def test_a_limit_outside_one_to_one_hundred_is_refused(value: Any) -> None:
    with pytest.raises(ConfigError):
        from agent_sessions.routes import _limit

        _limit(value, "profile x")


def test_a_profile_declares_the_alternative_and_its_engine_table(tmp_path: Any) -> None:
    """Rule: the alternative has its own launch table and model, while the default stays intact."""
    text = f"""
[profile.agent-sessions]
cwd = "{tmp_path}"
engine = "claude"
mode = "strict"
limit = 80

[profile.agent-sessions.alternative]
engine = "codex"
model = "gpt-5.6-luna"

[profile.agent-sessions.codex]
mode = "auto"
"""
    loaded = routes.parse(
        text,
        "routes.toml",
        {"claude": FakeWorker("claude"), "codex": FakeWorker("codex")},
    )
    found = loaded.profiles["agent-sessions"]
    assert found.limit == 80 and found.alternative is not None
    assert found.instance("agent-sessions", "codex").spec.mode == "auto"


def test_a_limit_needs_an_alternative_and_a_known_engine(tmp_path: Any) -> None:
    """Rule: a limit without a usable alternative is refused at routes check time."""
    with pytest.raises(ConfigError, match="alternative"):
        routes.parse(
            f'[profile.p]\ncwd = "{tmp_path}"\nengine = "claude"\nlimit = 80\n',
            "routes.toml",
            {"claude": FakeWorker("claude")},
        )
    with pytest.raises(ConfigError, match="alternative.engine"):
        routes.parse(
            f'[profile.p]\ncwd = "{tmp_path}"\nengine = "claude"\n'
            "alternative = { engine = \"missing\" }\n",
            "routes.toml",
            {"claude": FakeWorker("claude")},
        )
