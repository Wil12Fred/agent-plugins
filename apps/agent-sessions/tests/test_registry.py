"""Plugins are found by entry point, never named, and one that fails is skipped, not cached."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from agent_sessions.ports import CHANNELS, ENGINES, WORKERS
from agent_sessions.registry import Registry
from agent_sessions.testing import (
    FakeChannel,
    FakeEngine,
    FakeWorker,
    Point,
    check_channel,
    check_engine,
    check_worker,
    points,
)


def test_a_plugin_that_does_not_load_is_reported_and_the_rest_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule: one broken plugin must not take the session manager down, nor vanish silently."""
    found = [FakeEngine("late", order=20), Point("bad", ImportError("boom")), FakeEngine("early")]
    plugins = Registry(points(found))
    with caplog.at_level(logging.ERROR):
        assert [e.key for e in plugins.engines()] == ["early", "late"]
    assert "'bad'" in caplog.text and "boom" in caplog.text
    assert [f.problem for f in plugins.found(ENGINES) if f.problem] == ["does not load: boom"]


def test_a_failure_is_retried_on_reload_and_not_before() -> None:
    """Rule: a plugin fixed while the session manager runs loads without restarting it."""
    point = Point("agent", ImportError("not yet"))
    plugins = Registry(points([point]))
    assert plugins.engines() == ()
    point.found = FakeEngine("agent")
    assert plugins.engines() == ()
    plugins.reload()
    assert [e.key for e in plugins.engines()] == ["agent"]


@pytest.mark.parametrize(
    ("plugin", "said"),
    [(object(), "missing"), (FakeEngine, "is a class"), (FakeWorker("w"), "missing")],
)
def test_an_object_that_is_not_the_port_is_skipped(plugin: Any, said: str) -> None:
    plugins = Registry(points([Point("odd", plugin), FakeEngine("fine")]))
    assert [e.key for e in plugins.engines()] == ["fine"]
    assert [f.problem for f in plugins.all() if said in f.problem]


def test_enabled_plugins_and_their_order_are_configurable() -> None:
    loaded: list[str] = []

    class Spy(Point):
        def load(self) -> Any:
            loaded.append(self.name)
            return super().load()

    found = [Spy(k, FakeEngine(k)) for k in "abc"]
    plugins = Registry(points(found), {ENGINES: ("c", "a", "gone")})
    assert [e.key for e in plugins.engines()] == ["c", "a"]
    assert {f.name: f.problem for f in plugins.found(ENGINES)} == {
        "c": "",
        "a": "",
        "gone": "not installed",
        "b": "disabled",
    }
    assert "b" not in loaded  # what is disabled is not even imported


def test_a_repeated_key_is_refused_not_shadowed() -> None:
    plugins = Registry(points([Point("a", FakeEngine("x")), Point("b", FakeEngine("x"))]))
    assert len(plugins.engines()) == 1
    assert [f.name for f in plugins.all() if "repeats the key" in f.problem] == ["b"]


def test_groups_are_apart_and_may_be_empty() -> None:
    plugins = Registry(points(workers=[FakeWorker()], channels=[FakeChannel()]))
    assert plugins.engines() == () and set(plugins.workers()) == {"worker"}
    assert [(f.group, f.name) for f in plugins.all()] == [(WORKERS, "worker"), (CHANNELS, "chat")]


# --- the contract the plugins run themselves --------------------------------------
RAW = {"session": "w", "cwd": "/x"}


def test_the_fakes_keep_the_contract() -> None:
    check_engine(FakeEngine(sid="abc12345"))
    check_worker(FakeWorker(), RAW, other={**RAW, "mode": "strict"}, invalid={**RAW, "mode": "?"})
    check_channel(FakeChannel())


def test_the_contract_fails_when_a_rule_is_broken() -> None:
    """Control: a check nothing can fail proves nothing."""

    class Eager(FakeEngine):
        def resolve(self, sid: str) -> str | None:
            return sid

    class Loose(FakeWorker):
        def same(self, one: Any, other: Any) -> bool:
            return True

    class Greedy(FakeWorker):
        def owns(self, record: Any, sid: str) -> bool:
            return True

    class Lenient(FakeWorker):
        def parse(self, raw: Any, where: str) -> Any:
            return super().parse({**raw, "mode": raw.get("mode", "").strip("?") or "auto"}, where)

    class NoLive(FakeWorker):
        live = None

    class Grabby(FakeChannel):
        def parse_link(self, text: str) -> tuple[str, str] | None:
            return "C0CHANNEL", "1700000000.000100"

    for engine in (Eager(), object(), FakeEngine):
        with pytest.raises(AssertionError):
            check_engine(engine)
    for worker in (Loose(), Greedy(), Lenient(), NoLive()):
        with pytest.raises(AssertionError):
            check_worker(worker, RAW, other={**RAW, "mode": "strict"}, invalid={**RAW, "mode": "?"})
    with pytest.raises(AssertionError):
        check_channel(Grabby())


def test_a_plugin_under_the_group_name_before_the_rename_is_found_and_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule: the groups were ``gateway.<port>``. A plugin still registered there is found for
    one release and the log says what to rename, instead of vanishing from every listing."""
    from types import SimpleNamespace

    from agent_sessions import registry

    new, old, other = (SimpleNamespace(name=n) for n in ("new", "old", "other"))
    groups = {ENGINES: [new], "gateway.engines": [old], CHANNELS: [other]}
    monkeypatch.setattr(registry, "entry_points", lambda group: groups.get(group, []))
    with caplog.at_level(logging.WARNING):
        assert list(registry.installed_points(ENGINES)) == [new, old]
    assert "'old'" in caplog.text and "'gateway.engines'" in caplog.text
    assert repr(ENGINES) in caplog.text
    # Control: a group with nothing under its old name finds only its own, and logs nothing.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert list(registry.installed_points(CHANNELS)) == [other]
    assert caplog.text == ""
