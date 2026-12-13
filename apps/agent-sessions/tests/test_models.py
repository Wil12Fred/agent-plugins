"""Models: discovered per engine, numbered as ``engine:model``, offered by a keyed profile.

A keyed profile may offer several models (``allow`` globs, ``default``, ``[[models]]``)
instead of one ``engine``; each session is started on one of them, given in its engine's
``model_key``. The engines say which models there are; the catalog keeps it a minute.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from opscore.cli import run
from opscore.errors import ConfigError

from agent_sessions import catalog, cli, cli_common, keyed, routes
from agent_sessions.core import Seams
from agent_sessions.testing import FakeConversant, FakeWorker, points

SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    catalog.forget()
    monkeypatch.setattr(catalog, "clock", lambda: 50.0)


def toml(project: Path, tmp_path: Path, extra: str) -> str:
    schema = tmp_path / "s.json"
    schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
    return (
        "[profile.tutor]\n"
        f'cwd = "{project}"\n'
        "keyed = true\n"
        f'output_schema = "{schema}"\n'
        'archive_offline_after = "10m"\n'
        'archive_idle_after = "30m"\n' + extra
    )


def engines() -> dict[str, Any]:
    one, two = FakeConversant("talker"), FakeConversant("other")
    one.listed = [{"id": "a", "label": "A"}, {"id": "b", "label": "B", "available": False}]
    two.listed = [{"id": "x", "label": "X"}]
    return {"talker": one, "other": two, "plain": FakeWorker("plain")}


EXTRA = (
    'allow = ["talker:*"]\n'
    'default = "talker:a"\n'
    "[[profile.tutor.models]]\n"
    'id = "other:x"\n'
    'label = "The X"\n'
)


def test_a_profile_offering_models_starts_each_session_on_one(
    project: Path, tmp_path: Path
) -> None:
    loaded = routes.parse(toml(project, tmp_path, EXTRA), "r.toml", engines())
    tutor = loaded.profiles["tutor"]
    assert tutor.keyed is not None and tutor.keyed.models is not None
    assert tutor.engine == "talker"  # the default's
    assert sorted(tutor.engines) == ["other", "talker"]  # the plain worker cannot answer keys
    on_default = tutor.instance("tutor-u1")
    assert on_default.runtime.key == "talker" and on_default.spec.mode == "a"
    on_x = tutor.instance("tutor-u1", model="other:x")
    assert on_x.runtime.key == "other" and on_x.spec.mode == "x"
    with pytest.raises(ConfigError, match="does not offer model 'other:y'"):
        tutor.instance("tutor-u1", model="other:y")


def test_a_listed_model_carries_its_own_launch_keys(project: Path, tmp_path: Path) -> None:
    extra = 'default = "talker:a"\n[[profile.tutor.models]]\nid = "talker:a"\nmode = "strict"\n'
    tutor = routes.parse(toml(project, tmp_path, extra), "r", engines()).profiles["tutor"]
    # the model key wins over an override of the same key: the id says which model it is
    assert tutor.instance("tutor-u1", model="talker:a").spec.mode == "a"


def test_an_engine_that_takes_no_model_cannot_be_offered(project: Path, tmp_path: Path) -> None:
    class Fixed(FakeConversant):
        model_key = ""

    with pytest.raises(ConfigError, match="cannot be given a model"):
        routes.parse(
            toml(project, tmp_path, 'default = "fixed:a"\n'), "r", {"fixed": Fixed("fixed")}
        )


def test_a_model_id_names_its_engine() -> None:
    assert keyed.split("gateway-chat:local") == ("gateway-chat", "local")
    assert keyed.split("talker:org/model:7b") == ("talker", "org/model:7b")
    for bad in ("plain", ":x", "talker:", "talker: x"):
        with pytest.raises(ValueError):
            keyed.split(bad)


def test_the_catalog_numbers_every_engines_models(project: Path) -> None:
    found = engines()
    rows = catalog.engine_models(found)
    assert [(r["number"], r["id"], r["available"]) for r in rows] == [
        (1, "talker:a", True),
        (2, "talker:b", False),
        (3, "other:x", True),
    ]
    assert [r["id"] for r in catalog.engine_models(found, ("other",))] == ["other:x"]


@pytest.mark.parametrize(
    ("said", "kept"), [(475000, 475000), (0, None), (True, None), ("1k", None)]
)
def test_a_model_s_context_window_is_kept_when_it_is_a_count(said: Any, kept: Any) -> None:
    """Rule: an engine may say how many tokens a model holds at once; anything but a positive
    whole number is not a size, and a model that says none has ``None``."""
    found = engines()
    listed = found["other"].listed
    found["other"].listed = [{**listed[0], "context_window": said}]
    catalog.forget()
    rows = catalog.engine_models(found, ("other", "talker"))
    assert [r["context_window"] for r in rows if r["engine"] == "other"] == [kept]
    assert {r["context_window"] for r in rows if r["engine"] == "talker"} == {None}


def test_an_engine_that_cannot_list_is_one_row_saying_why() -> None:
    found = engines()

    def down(keys: Any) -> Any:
        raise RuntimeError("not signed in")

    found["other"].models = down
    rows = catalog.engine_models(found)
    assert rows[-1] == {
        "number": 3,
        "id": "other:*",
        "engine": "other",
        "label": "*",
        "available": False,
        "reason": "not signed in",
    }


def test_what_a_profile_offers(project: Path, tmp_path: Path) -> None:
    tutor = routes.parse(toml(project, tmp_path, EXTRA), "r", engines()).profiles["tutor"]
    rows, default = catalog.profile_models(tutor)
    assert default == "talker:a"
    assert [(r["id"], r["label"]) for r in rows] == [
        ("talker:a", "A"),
        ("other:x", "The X"),
        ("talker:b", "B"),
    ]
    assert catalog.offers(tutor, "talker:b") and not catalog.offers(tutor, "other:y")


# --- the command --------------------------------------------------------------
Invoke = Callable[..., tuple[int, dict[str, Any]]]


@pytest.fixture
def invoke(capsys: pytest.CaptureFixture[str]) -> Invoke:
    def call(*argv: str) -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_:
            run(cli.app, list(argv))
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out
        return int(exit_.value.code or 0), json.loads(out[0])

    return call


def test_models_lists_them_numbered_and_by_profile(
    invoke: Invoke, monkeypatch: pytest.MonkeyPatch, project: Path, tmp_path: Path
) -> None:
    found = engines()
    workers = [found["talker"], found["other"], found["plain"]]
    monkeypatch.setattr(cli_common, "seams", Seams(points=points(workers=workers)))
    file = tmp_path / "routes.toml"
    file.write_text(toml(project, tmp_path, EXTRA))
    monkeypatch.setenv("AGENT_SESSIONS_ROUTES_FILE", str(file))
    code, env = invoke("models", "--json")
    assert code == 0  # the installed engines in the registry's order: by name
    assert [(r["number"], r["id"]) for r in env["data"]] == [
        (1, "other:x"),
        (2, "talker:a"),
        (3, "talker:b"),
    ]
    _, env = invoke("models", "--engine", "other", "--json")
    assert [r["id"] for r in env["data"]] == ["other:x"]
    _, env = invoke("models", "--profile", "tutor", "--json")
    assert [(r["id"], r["default"]) for r in env["data"]] == [
        ("talker:a", True),
        ("other:x", False),
        ("talker:b", False),
    ]
    code, env = invoke("models", "--profile", "nope", "--json")
    assert code != 0 and "no keyed profile 'nope'" in env["message"]


@pytest.mark.parametrize(("said", "kept"), [("Group", {"Group"}), ("", set()), (3, set())])
def test_a_model_s_category_is_its_engine_s_word(said: Any, kept: set[str]) -> None:
    """Rule: the catalog passes the group on and never infers one: it knows no engine."""
    found = engines()
    found["other"].listed = [{"id": "x", "label": "X", "category": said}]
    rows = catalog.engine_models(found)
    assert {r["category"] for r in rows if "category" in r} == kept
