"""Keyed profiles: one session per channel key, declared with their timers and schema.

Every required key is refused when missing, naming it: a guessed timer would archive a
conversation nobody chose to archive, or never archive one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError

from agent_sessions import keyed, routes
from agent_sessions.testing import FakeConversant, FakeWorker

SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}


@pytest.fixture
def schema(tmp_path: Path) -> Path:
    path = tmp_path / "answer.schema.json"
    path.write_text(json.dumps(SCHEMA), encoding="utf-8")
    return path


def profile_toml(project: Path, schema: Path, name: str = "tutor", **keys: Any) -> str:
    base: dict[str, Any] = {
        "engine": "talker",
        "cwd": str(project),
        "instances": 2,
        "keyed": True,
        "output_schema": str(schema),
        "archive_offline_after": "10m",
        "archive_idle_after": "30m",
    }
    base.update(keys)
    lines = [f"[profile.{name}]"]
    lines += [f"{k} = {json.dumps(v)}" for k, v in base.items() if v is not None]
    return "\n".join(lines) + "\n"


def parse(text: str, **runtimes: Any) -> routes.Routes:
    found = runtimes or {"talker": FakeConversant()}
    return routes.parse(text, "r.toml", found)


def test_a_keyed_profile_parses_with_its_timers_and_schema(project: Path, schema: Path) -> None:
    """Rule: durations read as seconds; the schema is loaded once; a file of keyed profiles
    alone needs no [[route]]."""
    loaded = parse(profile_toml(project, schema))
    tutor = loaded.profiles["tutor"]
    assert tutor.keyed is not None and tutor.instances == 2
    assert (tutor.keyed.offline_after, tutor.keyed.idle_after) == (600.0, 1800.0)
    assert tutor.keyed.schema == SCHEMA and loaded.routes == ()


@pytest.mark.parametrize("key", keyed.REQUIRED)
def test_each_keyed_key_is_required_and_has_no_default(
    project: Path, schema: Path, key: str
) -> None:
    """Rule: no built-in timer or schema; the refusal names the key."""
    with pytest.raises(ConfigError, match=key):
        parse(profile_toml(project, schema, **{key: None}))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("archive_idle_after", "0s"),
        ("archive_idle_after", "soon"),
        ("archive_offline_after", True),
        ("output_schema", "relative.json"),
        ("keyed", "yes"),
    ],
)
def test_a_wrong_value_is_refused_naming_the_key(
    project: Path, schema: Path, key: str, value: Any
) -> None:
    with pytest.raises(ConfigError, match=key):
        parse(profile_toml(project, schema, **{key: value}))


def test_a_schema_that_is_not_an_object_schema_is_refused(project: Path, tmp_path: Path) -> None:
    """Rule: every answer is an object; a schema that cannot say so is refused at load."""
    bad = tmp_path / "bad.json"
    bad.write_text('{"type": "array"}', encoding="utf-8")
    with pytest.raises(ConfigError, match="not a usable schema"):
        parse(profile_toml(project, bad))


def test_a_keyed_key_on_a_plain_profile_is_refused(project: Path, schema: Path) -> None:
    """Rule: a timer on a profile that is not keyed would be silently ignored."""
    with pytest.raises(ConfigError, match="belongs to a keyed profile"):
        parse(profile_toml(project, schema, keyed=None) + '[[route]]\nname = "x"\n')


def test_the_engine_must_converse(project: Path, schema: Path) -> None:
    """Rule: a runtime without ``converse`` cannot answer a key. Control: one with it can."""
    with pytest.raises(ConfigError, match="cannot answer a keyed session"):
        parse(profile_toml(project, schema), talker=FakeWorker("talker"))
    assert parse(profile_toml(project, schema)).profiles["tutor"].keyed


def test_a_runtime_with_terminals_must_run_headless(project: Path, schema: Path) -> None:
    """Rule: a turn answers and exits; a runtime that has terminals runs keyed sessions headless.
    Control: terminal = "headless" is accepted."""
    talker = FakeConversant(terminals=True)
    with pytest.raises(ConfigError, match="headless"):
        parse(profile_toml(project, schema), talker=talker)
    found = parse(profile_toml(project, schema, terminal="headless"), talker=talker)
    assert found.profiles["tutor"].keyed is not None


def test_a_keyed_profile_is_never_a_worker_the_service_keeps(project: Path, schema: Path) -> None:
    """Rule: its sessions start when a key writes, never with the service, not even recorded
    ones; ``enabled`` is refused. Control: a plain profile of one instance is a worker."""
    text = profile_toml(project, schema, instances=1)
    text += f'[profile.plain]\nengine = "talker"\ncwd = "{project}"\nenabled = false\n'
    loaded = parse(text)
    assert set(loaded.workers({"tutor-u1": "tutor"})) == {"plain"}
    with pytest.raises(ConfigError, match="enabled"):
        parse(profile_toml(project, schema, enabled=False))


def test_a_route_cannot_name_a_keyed_profile(project: Path, schema: Path) -> None:
    text = profile_toml(project, schema) + (
        '[[route]]\nname = "r"\nchannels = ["C1"]\ntrigger = "*"\ninstructions = "x"\n'
        'worker_profile = "tutor"\n'
    )
    with pytest.raises(ConfigError, match="is keyed"):
        parse(text)


def test_a_session_is_named_after_its_key() -> None:
    """Rule: ``<profile>-<key>``; a key that could be a path is refused. Control: ids pass."""
    assert keyed.session("tutor", "u-1_A") == "tutor-u-1_A"
    for bad in ("../x", "a/b", "", "-lead", "x" * 129):
        with pytest.raises(ConfigError):
            keyed.session("tutor", bad)


def test_durations() -> None:
    assert [keyed.duration(v, "w", "k") for v in ("45s", "10m", "2h", "1d", 90, "1.5m")] == [
        45.0,
        600.0,
        7200.0,
        86400.0,
        90.0,
        90.0,
    ]


def test_activity_labels_are_one_line_words_or_refused(project: Path, schema: Path) -> None:
    """Rule: ``activity_labels`` is a table of short one-line words; anything else is refused
    naming the key. Control: a good table is kept, trimmed, and absent is empty."""
    plain = profile_toml(project, schema)
    assert parse(plain).profiles["tutor"].keyed.activity_labels == {}  # type: ignore[union-attr]
    good = plain + 'activity_labels = { knowledge_search = " Searching the lessons " }\n'
    found = parse(good).profiles["tutor"].keyed
    assert found is not None
    assert found.activity_labels == {"knowledge_search": "Searching the lessons"}
    assert found.summary()["activity_labels"] == {"knowledge_search": "Searching the lessons"}
    for bad in (
        'activity_labels = "Searching"',
        'activity_labels = { knowledge_search = "" }',
        'activity_labels = { knowledge_search = "two\\nlines" }',
        'activity_labels = { knowledge_search = 3 }',
        f'activity_labels = {{ knowledge_search = "{"x" * 81}" }}',
    ):
        with pytest.raises(ConfigError) as refused:
            parse(plain + bad + "\n")
        assert "activity_labels" in refused.value.message, bad
