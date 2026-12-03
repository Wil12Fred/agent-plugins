"""Configuration: precedence, provenance, aliases and refusals."""

from __future__ import annotations

import contextvars
import tomllib
from pathlib import Path

import pytest

from opscore import config
from opscore.config import Product, Provider, Setting, count, path, text, words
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
        (config.path, Path("/x"), Path("/x")),
        (config.words, ("a",), ("a",)),
        (config.seconds, "0", 0.0),
        (config.period, 0.5, 0.5),
        (config.count, 0, 0),
        (config.size, "1", 1),
        (config.program, " x ", "x"),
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
        (config.seconds, -1),
        (config.seconds, "nan"),
        (config.period, 0),
        (config.count, -1),
        (config.size, 0),
        (config.program, " "),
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


def test_a_default_is_parsed_like_any_other_value() -> None:
    """Rule: ``~`` in a default is the home directory, and a list default is a tuple. Two
    products expanded theirs by hand, and a third one forgot."""
    product = Product(
        "demo",
        (
            Setting("home", path, "~/x", "Where."),
            Setting("names", words, ["a"], "Which."),
            Setting("none", path, None, "Nothing yet."),
        ),
    )
    found = product.load(environ={})
    assert found["home"] == Path.home() / "x"
    assert found["names"] == ("a",)
    assert found["none"] is None


def test_a_default_that_does_not_parse_is_refused() -> None:
    """Control: the parser does run."""
    with pytest.raises(ConfigError):
        Product("demo", (Setting("n", count, -1, "How many."),)).load(environ={})


def test_a_program_may_have_its_own_defaults_below_everything_configured() -> None:
    product = Product("demo", (Setting("command", text, "demo", "What to run.", "DEMO_COMMAND"),))
    mine = {"command": "mine"}
    assert product.load(environ={}, defaults=mine)["command"] == "mine"
    assert product.load(environ={"DEMO_COMMAND": "x"}, defaults=mine)["command"] == "x"
    assert product.load(environ={}, defaults=mine).values["command"].source == "default"


def test_a_provider_answers_when_asked_and_can_be_replaced() -> None:
    """Rule: nothing is fixed at import; a replacement is for this context only."""
    asked: list[int] = []
    provider = Provider("demo", lambda: asked.append(1) or len(asked))
    assert (provider.current(), provider.current()) == (1, 2)

    def inside() -> int:
        provider.use(lambda: 99)
        return provider.current()

    assert contextvars.copy_context().run(inside) == 99
    assert provider.current() == 3


def test_half_a_save_does_not_take_a_running_process_down(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule: while the file does not parse, what it last held stays, and it is said once.
    Control: a file that never parsed is refused."""
    variables = env(tmp_path, "wait = 7")
    file = tmp_path / "tool/config.toml"
    assert TOOL.load(environ=variables)["wait"] == 7
    file.write_text("wait = [")
    assert [TOOL.load(environ=variables)["wait"] for _ in range(3)] == [7, 7, 7]
    assert len([r for r in caplog.records if "keeping what it last held" in r.message]) == 1
    file.write_text("wait = 9")
    assert TOOL.load(environ=variables)["wait"] == 9
    file.write_text("wait = [")
    TOOL.load(environ=variables)
    assert len([r for r in caplog.records if "keeping what it last held" in r.message]) == 2
    (tmp_path / "new").mkdir()
    with pytest.raises(ConfigError, match="fix the file|config file"):
        TOOL.load(environ=env(tmp_path / "new", "wait = ["))


def test_no_value_is_in_a_repr() -> None:
    """Rule: an object in a log line or a failed assertion prints its fields, tokens included."""
    found = TOOL.load(environ={"TOOL_TOKEN": "s3cret-value"})
    assert "s3cret-value" not in repr(found) and found["token"] == "s3cret-value"
