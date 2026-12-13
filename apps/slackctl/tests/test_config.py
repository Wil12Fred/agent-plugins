"""Several apps: each call is made by the one that was meant, or not at all."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ConfigError, ValidationError

from slackctl import cli, config

TWO = """
[apps.support]
bot = "env:SUPPORT_BOT"
app = "keyring:support/app"

[apps.sales]
bot = "env:SALES_BOT"
"""


def write(text: str) -> Path:
    file = config.path()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    return file


@pytest.fixture
def two(monkeypatch: pytest.MonkeyPatch) -> None:
    write(TWO)
    monkeypatch.setenv("SUPPORT_BOT", "xoxb-support")
    monkeypatch.setenv("SALES_BOT", "xoxb-sales")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-variables")


@pytest.mark.usefixtures("two")
def test_rule_each_app_uses_its_own_token(monkeypatch: pytest.MonkeyPatch) -> None:
    assert config.token("bot", "support") == "xoxb-support"
    assert config.token("bot", "sales") == "xoxb-sales"
    assert config.token("bot") == "xoxb-variables"  # control: none named
    monkeypatch.setenv(config.APP_ENV, "sales")
    assert config.token("bot") == "xoxb-sales"
    assert config.token("bot", "support") == "xoxb-support"  # the option wins
    monkeypatch.delenv(config.APP_ENV)
    write('default = "support"\n' + TWO)
    assert config.token("bot") == "xoxb-support"


@pytest.mark.usefixtures("two")
def test_rule_a_token_an_app_lacks_is_never_another_apps(monkeypatch: pytest.MonkeyPatch) -> None:
    """Falling back to the variables would post as somebody else, and look right."""
    monkeypatch.setenv("SLACK_TOKEN", "xoxp-variables")
    with pytest.raises(ConfigError, match="'sales' has no user token"):
        config.token("user", "sales")
    monkeypatch.delenv("SALES_BOT")
    with pytest.raises(ConfigError, match="env:SALES_BOT, is empty or missing"):
        config.token("bot", "sales")
    with pytest.raises(ConfigError, match="no Slack app 'saels'") as caught:
        config.token("bot", "saels")
    assert "sales, support" in str(caught.value.detail)


def test_rule_a_token_in_the_file_is_refused_and_not_shown() -> None:
    write('[apps.support]\nbot = "xoxb-123-secret"\n')
    with pytest.raises(ConfigError, match="holds a token") as caught:
        config.load()
    assert "secret" not in f"{caught.value.message} {caught.value.detail}"


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[apps", "cannot be read"),
        ("[app.x]", "unknown key 'app'"),
        ('[apps.x]\nbto = "env:A"', "unknown key 'bto'"),
        ('[apps.x]\nbot = "A"', 'must be "env:VARIABLE"'),
        ('[apps.x]\nbot = "keyring:only"', 'must be "env:VARIABLE"'),
        ("[apps.x]\nbot = 3", 'must be "env:VARIABLE"'),
        ('[apps."X Y"]\nbot = "env:A"', "a name is lowercase"),
        ('default = "y"\n[apps.x]\nbot = "env:A"', "not one of its apps"),
    ],
)
def test_rule_a_wrong_file_is_refused_naming_what_is_wrong(text: str, said: str) -> None:
    write(text)
    with pytest.raises(ConfigError) as caught:
        config.load()
    assert said in caught.value.message


def test_rule_a_file_somebody_pointed_at_must_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    assert config.load().apps == {}  # control: nobody asked
    monkeypatch.setenv(config.CONFIG_ENV, "/no/such/file.toml")
    with pytest.raises(ConfigError, match="points at it"):
        config.load()


def test_rule_a_method_goes_with_the_only_token_it_accepts() -> None:
    assert config.identity_for("apps.connections.open") == "app"
    assert config.identity_for("apps.manifest.update") == "config"
    assert config.identity_for("chat.postMessage") == "user"
    assert config.identity_for("chat.postMessage", "bot") == "bot"
    with pytest.raises(ValidationError, match="--as is one of"):
        config.identity_for("auth.test", "robot")


@pytest.mark.usefixtures("two")
def test_rule_the_list_says_what_is_set_and_shows_no_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from opscore.output import Output, set_output

    set_output(Output(json_mode=True, quiet=True))
    try:
        cli.apps_list()
    finally:
        set_output(Output(json_mode=False, quiet=False))
    out = capsys.readouterr().out
    rows: dict[str, Any] = {r["name"]: r for r in json.loads(out)["data"]["apps"]}
    assert rows["support"]["tokens"]["bot"] == "set"
    assert rows["support"]["tokens"]["app"] == "missing"  # the keyring has no such entry
    assert rows["sales"]["tokens"]["user"] == "not configured"
    assert rows["(environment variables)"]["used_by_default"] is True
    assert "xoxb" not in out


def test_rule_the_example_is_a_valid_file() -> None:
    write(config.EXAMPLE)
    assert set(config.load().apps["support"]) == set(config.IDENTITIES)
