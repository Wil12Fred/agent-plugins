"""Which application a session works for: what its profile says, and nothing known here."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from opscore.errors import ConfigError
from test_keyed import parse, profile_toml

from agent_sessions import core
from agent_sessions import settings as settings_mod
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine

KEYED = ("keyed", "output_schema", "archive_offline_after", "archive_idle_after")


@pytest.fixture
def schema(tmp_path: Path) -> Path:
    path = tmp_path / "answer.schema.json"
    path.write_text('{"type": "object"}', encoding="utf-8")
    return path


def folder(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


def records(**held: dict[str, Any]) -> Any:
    return SimpleNamespace(
        instances=dict, engines=dict, worker_record=lambda name: held.get(name, {})
    )


def test_a_row_is_told_by_its_profile_and_any_other_is_nobodys(
    tmp_path: Path, schema: Path
) -> None:
    """Rule: a keyed profile's sessions are known by their folder, a worker's own by its record;
    another session in a worker's project is not the worker's."""
    own, shop = folder(tmp_path, "own"), folder(tmp_path, "shop")
    plain = dict.fromkeys(KEYED) | {"instances": 1}
    loaded = parse(
        profile_toml(own, schema, "guide", app="The guide")
        + profile_toml(shop, schema, "clerk", app="The shop", **plain)
    )
    find = core.app_of(loaded, records(clerk={"sid": "c1"}))
    assert find({"sid": "x", "project": f"{own}/"}) == "The guide"
    assert find({"sid": "c1", "project": str(shop)}) == "The shop"
    assert find({"sid": "c2", "project": str(shop)}) == ""


def test_two_that_disagree_about_a_folder_say_nothing(tmp_path: Path, schema: Path) -> None:
    """Rule: refuse rather than guess. Control: two that agree are believed."""
    own = folder(tmp_path, "own")
    for other, told in (("Two", ""), ("One", "One")):
        loaded = parse(
            profile_toml(own, schema, "a", app="One") + profile_toml(own, schema, "b", app=other)
        )
        assert core.app_of(loaded, records())({"project": str(own)}) == told


@pytest.mark.parametrize("app", ["", "x" * 41, "two\nlines", 7])
def test_a_name_that_is_none_is_refused(tmp_path: Path, schema: Path, app: object) -> None:
    with pytest.raises(ConfigError, match="'app'"):
        parse(profile_toml(folder(tmp_path, "own"), schema, app=app))


def test_a_listing_says_it_and_can_be_asked_for_one() -> None:
    """Rule: the filter is the listing's, so every face has it. Broken routes do not stop a
    listing that did not ask for an application, and do stop one that did."""
    engine = FakeEngine(rows=[{"sid": "1", "project": "/a"}, {"sid": "2", "project": "/b"}])
    settings = settings_mod.load({}, {})

    def broken() -> Any:
        raise ConfigError("routes do not validate")

    good = Sessions(
        lambda: (engine,), settings, apps=lambda: lambda row: "A" if row["project"] == "/a" else ""
    )
    assert [r["app"] for r in good.list_all()] == ["A", ""]
    assert [r["sid"] for r in good.list_all(app="A")] == ["1"]
    bad = Sessions(lambda: (engine,), settings, apps=broken)
    assert [r["app"] for r in bad.list_all()] == ["", ""]
    with pytest.raises(ConfigError):
        bad.list_all(app="A")
