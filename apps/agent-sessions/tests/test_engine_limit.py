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


class FakeCodex(FakeWorker):
    def keys(self) -> frozenset[str]:
        return frozenset({"session", "cwd", "model", "sandbox", "approval", "config"})

    def parse(self, raw: Any, where: str) -> tuple[Any, list[str]]:
        return SimpleNamespace(**dict(raw)), []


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
    """Rule: a reading remains valid until its plan window resets, not for an age cutoff."""
    rows = [
        {"engine": "claude", "percent": 99, "resets_at": 900},
        {"engine": "claude", "percent": 72, "resets_at": 2000},
    ]
    found, problem = engine_limit.usage(("limits",), now=999, run=lambda *a, **k: result(rows))
    assert found == {"claude": 72.0} and problem == ""


def test_usage_drops_a_percent_after_the_window_reset() -> None:
    """Rule: a percent from a reset window is unknown until a new reading arrives."""
    rows = [{"engine": "claude", "percent": 99, "resets_at": 1000}]
    found, problem = engine_limit.usage(("limits",), now=1000, run=lambda *a, **k: result(rows))
    assert found == {} and problem == "limits unknown or stale"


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


def test_usage_allows_the_realistic_slow_command_and_names_missing_binary() -> None:
    """Rule: startup allows 45 seconds, and a missing configured path is explicit."""
    seen: dict[str, Any] = {}

    def run(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return result([])

    engine_limit.usage(("limits",), run=run)
    assert seen["timeout"] == 45.0
    def missing_run(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError(2, "not found")

    missing, reason = engine_limit.usage(("not-installed",), run=missing_run)
    assert missing == {} and "command not found" in reason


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


def test_unknown_alternative_does_not_block_a_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: only a known alternative at 100% blocks switching; unknown is usable."""
    monkeypatch.setattr(engine_limit, "usage", lambda *a, **k: ({"claude": 85.0}, ""))
    found = engine_limit.choices({"agent-sessions": profile()}, ("limits",), now=1001)
    assert found["agent-sessions"].engine == "codex"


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
limit = 80

[profile.agent-sessions.alternative]
engine = "codex"
model = "gpt-5.6-luna"

[profile.agent-sessions.codex]
sandbox = "danger-full-access"
"""
    loaded = routes.parse(
        text,
        "routes.toml",
        {"claude": FakeWorker("claude"), "codex": FakeCodex()},
    )
    found = loaded.profiles["agent-sessions"]
    assert found.limit == 80 and found.alternative is not None
    assert found.instance("agent-sessions", "codex").spec.sandbox == "danger-full-access"


def test_a_limit_needs_an_alternative_and_a_known_engine(tmp_path: Any) -> None:
    """Rule: a limit without a usable alternative is refused at routes check time."""
    with pytest.raises(ConfigError, match="alternative"):
        routes.parse(
            f'[profile.p]\ncwd = "{tmp_path}"\nengine = "claude"\nlimit = 80\n',
            "routes.toml",
            {"claude": FakeWorker("claude")},
        )
    loaded = routes.parse(
        f'[profile.p]\ncwd = "{tmp_path}"\nengine = "claude"\n'
        "alternative = { engine = \"missing\" }\n",
        "routes.toml",
        {"claude": FakeWorker("claude")},
    )
    assert loaded.profiles["p"].alternative is None
    assert any("alternative.engine" in warning for warning in loaded.warnings)


def test_bad_alternative_restriction_keeps_the_default_profile(tmp_path: Any) -> None:
    """Rule: an invalid alternative is refused without taking down its default worker."""
    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
mode = "strict"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"

[profile.p.codex]
sandbox = "danger-full-access"
'''
    loaded = routes.parse(
        text,
        "routes.toml",
        {"claude": FakeWorker("claude"), "codex": FakeCodex()},
    )
    assert loaded.profiles["p"].alternative is None
    assert any(
        "cannot carry" in warning and "mode" in warning
        for warning in loaded.warnings
    )


def test_covered_keys_explain_a_known_restriction_and_are_reported_in_the_plan(
    tmp_path: Any,
) -> None:
    """Rule: an explicitly covered default key makes the alternative valid and visible."""
    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
mode = "strict"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"
covered = ["mode"]

[profile.p.codex]
sandbox = "danger-full-access"
'''
    loaded = routes.parse(
        text, "routes.toml", {"claude": FakeWorker("claude"), "codex": FakeCodex()}
    )
    found = loaded.profiles["p"]
    assert found.alternative is not None and found.alternative.covered == ("mode",)
    assert any("leaves out keys mode" in warning for warning in loaded.warnings)


@pytest.mark.parametrize("covered", ["missing", "sandbox"])
def test_covered_must_be_a_default_key_absent_from_the_alternative(
    tmp_path: Any, covered: str
) -> None:
    """Rule: stale coverage cannot hide a new restriction or a key Codex already carries."""
    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
mode = "strict"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"
covered = ["{covered}"]

[profile.p.codex]
sandbox = "danger-full-access"
'''
    with pytest.raises(ConfigError, match="alternative.covered"):
        routes.parse(
            text, "routes.toml", {"claude": FakeWorker("claude"), "codex": FakeCodex()}
        )


def test_missing_alternative_keys_are_reported_all_at_once(tmp_path: Any) -> None:
    """Rule: an unlisted restriction names every missing key, not just the first one."""
    class Claude(FakeWorker):
        def keys(self) -> frozenset[str]:
            return super().keys() | {"plugin_dirs"}

    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
mode = "strict"
plugin_dirs = ["plugins"]
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"

[profile.p.codex]
sandbox = "danger-full-access"
'''
    loaded = routes.parse(
        text, "routes.toml", {"claude": Claude("claude"), "codex": FakeCodex()}
    )
    [warning] = [w for w in loaded.warnings if "cannot carry" in w]
    assert "mode" in warning and "plugin_dirs" in warning


def test_codex_never_approval_warns_for_unapproved_mcp_servers() -> None:
    """Rule: approval=never needs explicit pre-approval for every configured MCP server."""
    from agent_sessions.routes import _approval_warnings

    warnings = _approval_warnings(
        {
            "approval": "never",
            "config": ['mcp_servers.ready.default_tools_approval_mode="approve"'],
        },
        {"ready": "url", "missing": "url"},
        "profile p (codex)",
    )
    assert warnings and "missing" in warnings[0] and "ready" not in warnings[0]


def test_codex_alternative_mcp_tools_become_config_overrides(tmp_path: Any) -> None:
    """Rule: per-server Codex tool restrictions reach mcp_servers.<name> config keys."""
    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"

[profile.p.codex]
sandbox = "danger-full-access"
approval = "on-request"

[profile.p.codex.mcp_servers.tools]
enabled_tools = ["search"]
disabled_tools = ["write"]
'''
    loaded = routes.parse(
        text,
        "routes.toml",
        {"claude": FakeWorker("claude"), "codex": FakeCodex()},
    )
    config = loaded.profiles["p"].instance("p", "codex").spec.config
    assert "mcp_servers.tools.enabled_tools=[\"search\"]" in config
    assert "mcp_servers.tools.disabled_tools=[\"write\"]" in config


def test_unknown_key_in_codex_alternative_mcp_table_is_refused(tmp_path: Any) -> None:
    """Rule: an unknown alternative restriction is an error, never an ignored warning."""
    text = f'''
[profile.p]
cwd = "{tmp_path}"
engine = "claude"
limit = 80

[profile.p.alternative]
engine = "codex"
model = "model"

[profile.p.codex]
sandbox = "danger-full-access"
approval = "on-request"

[profile.p.codex.mcp_servers.tools]
surprise = ["x"]
'''
    with pytest.raises(ConfigError, match="surprise"):
        routes.parse(
            text,
            "routes.toml",
            {"claude": FakeWorker("claude"), "codex": FakeCodex()},
        )
