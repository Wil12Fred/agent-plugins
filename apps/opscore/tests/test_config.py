"""Configuration: precedence, provenance, aliases and refusals."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from opscore import config
from opscore.config import Product, Setting
from opscore.errors import ConfigError

WAIT = Setting("wait", config.number, 1.0, "Seconds to wait.", "TOOL_WAIT", ("OLD_WAIT",))
TOKEN = Setting("token", config.text, "", "Token.", "TOOL_TOKEN", secret=True)
TOOL = Product("tool", (WAIT, TOKEN), frozenset({"routes"}))


def env(tmp_path: Path, body: str = "", **extra: str) -> dict[str, str]:
    folder = tmp_path / "tool"
    folder.mkdir(exist_ok=True)
    if body:
        (folder / "config.toml").write_text(body)
    return {"XDG_CONFIG_HOME": str(tmp_path), **extra}


def test_option_beats_environment_beats_file_beats_default(tmp_path: Path) -> None:
    """Rule: the precedence, with the source of each value."""
    e = env(tmp_path)
    assert TOOL.load(environ=e).values["wait"] == config.Value(1.0, "default")
    e = env(tmp_path, "wait = 2")
    assert TOOL.load(environ=e)["wait"] == 2.0
    assert TOOL.load(environ=e).values["wait"].source.startswith("file ")
    e["TOOL_WAIT"] = "3"
    assert TOOL.load(environ=e).values["wait"] == config.Value(3.0, "env TOOL_WAIT")
    assert TOOL.load(environ=e, options={"wait": 4}).values["wait"].source == "option"
    assert TOOL.load(environ=e, options={"wait": None})["wait"] == 3.0


def test_an_old_name_works_and_is_reported_and_the_new_one_wins(tmp_path: Path) -> None:
    e = env(tmp_path, OLD_WAIT="5")
    found = TOOL.load(environ=e).values["wait"]
    assert (found.value, found.deprecated) == (5.0, "use TOOL_WAIT")
    e["TOOL_WAIT"] = "6"
    assert TOOL.load(environ=e).values["wait"] == config.Value(6.0, "env TOOL_WAIT")


def test_an_empty_variable_is_unset(tmp_path: Path) -> None:
    assert TOOL.load(environ=env(tmp_path, TOOL_WAIT="  "))["wait"] == 1.0


def test_a_secret_is_never_shown_nor_echoed_in_an_error(tmp_path: Path) -> None:
    shown = TOOL.load(environ=env(tmp_path, TOOL_TOKEN="sk-very-secret-value")).show()
    assert "sk-very-secret-value" not in str(shown)
    bad = Product("tool", (Setting("token", config.number, 0, "Token.", "T", secret=True),))
    with pytest.raises(ConfigError) as caught:
        bad.load(environ={**env(tmp_path), "T": "sk-very-secret-value"})
    assert "sk-very-secret-value" not in caught.value.args[0]


def test_a_bad_value_names_where_it_is_and_an_unknown_key_only_warns(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="config.toml: wait"):
        TOOL.load(environ=env(tmp_path, 'wait = "soon"'))
    found = TOOL.load(environ=env(tmp_path, "wiat = 2\n[routes]\na = 1"))
    assert len(found.warnings) == 1 and "wiat" in found.warnings[0]


def test_an_explicit_file_that_is_missing_is_refused(tmp_path: Path) -> None:
    """Rule: falling back would run a configuration nobody asked for."""
    with pytest.raises(ConfigError, match="TOOL_CONFIG"):
        TOOL.load(environ={"TOOL_CONFIG": str(tmp_path / "no.toml")})
    assert TOOL.load(environ=env(tmp_path))["wait"] == 1.0  # control: none at all is fine


@pytest.mark.parametrize(
    ("parse", "raw", "want"),
    [
        (config.flag, "yes", True),
        (config.flag, False, False),
        (config.words, "a, b c", ("a", "b", "c")),
        (config.words, ["a"], ("a",)),
        (config.integer, "7", 7),
        (config.path, "/x", Path("/x")),
    ],
)
def test_parsers_accept(parse: object, raw: object, want: object) -> None:
    assert parse(raw) == want  # type: ignore[operator]


@pytest.mark.parametrize(
    ("parse", "raw"),
    [
        (config.flag, "maybe"),
        (config.number, True),
        (config.integer, 1.5),
        (config.path, ""),
        (config.path, "relative"),
        (config.words, [1]),
        (config.text, 3),
    ],
)
def test_parsers_refuse(parse: object, raw: object) -> None:
    with pytest.raises(ValueError):
        parse(raw)  # type: ignore[operator]


def test_the_example_is_valid_once_uncommented() -> None:
    body = "\n".join(
        line[2:] for line in TOOL.example().splitlines() if line.startswith("# ") and " = " in line
    )
    assert tomllib.loads(body) == {"wait": 1.0, "token": ""}
