"""Configuration: precedence, old names, the sentences, and where the files are."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from opscore.errors import ConfigError

from gateway import settings, texts
from gateway.settings import PRODUCT


@pytest.mark.parametrize(
    ("key", "name", "raw", "value"),
    [
        ("control_channels", "SLACK_CHANNEL_ID", "C1", {"": "C1"}),
        ("allowed_users", "SLACK_ALLOWED_USER_IDS", "U1, U2", ("U1", "U2")),
        ("allowed_users", "SLACK_PRIVATE_USER_ID", "U1", ("U1",)),
        ("mention_user", "SLACK_PRIVATE_USER_ID", "U1", "U1"),
        ("new_session_cwd", "NEW_SESSION_CWD", "/w", Path("/w")),
        ("new_session_cwd", "CODEX_SESSIONS_NEW_SESSION_CWD", "/w", Path("/w")),
        ("new_session_terminal", "NEW_SESSION_TERMINAL", "t", "t"),
        ("watchdog_seconds", "SLACK_WATCHDOG_SECONDS", "60", 60),
        ("state_file", "SLACK_ALERTS_STATE", "/s.json", Path("/s.json")),
        ("ledger_file", "SLACKBRIDGE_ITEMS_FILE", "/i.json", Path("/i.json")),
        ("routes_file", "SLACKBRIDGE_ROUTES_FILE", "/r.toml", Path("/r.toml")),
        ("command", "SLACKBRIDGE_BIN", "/b", "/b"),
        ("terminal_statuses", "SLACKBRIDGE_TERMINAL_STATUSES", "A - B, C", ("A - B", "C")),
    ],
)
def test_an_old_name_works_and_says_what_replaces_it(
    key: str, name: str, raw: str, value: object
) -> None:
    found = settings.load(environ={name: raw})
    assert found[key] == value
    row = next(r for r in found.show() if r["key"] == key)
    assert row["deprecated"] == f"use GATEWAY_{key.upper()}" and row["source"] == f"env {name}"
    new = settings.load(environ={name: "ignored", f"GATEWAY_{key.upper()}": raw})
    assert new[key] == value  # the new name wins


def test_no_credential_is_an_alias() -> None:
    """Rule: a channel's tokens are its own package's business."""
    names = [a for s in PRODUCT.settings for a in s.aliases]
    assert names and not [n for n in names if "TOKEN" in n or "KEY" in n]


def test_the_control_channel_is_per_plugin_with_one_for_all() -> None:
    found = settings.load({"control_channels": "chat=C1 C2"}, {})
    assert found.control_channel("chat") == "C1" and found.control_channel("other") == "C2"
    table = settings.load({"control_channels": {"chat": "C1"}}, {})
    assert table.control_channel("chat") == "C1" and table.control_channel("other") == ""
    assert settings.load({}, {}).control_channel("chat") == ""


def test_the_files_are_read_where_they_always_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    state = tmp_path / ".local" / "state" / "slackbridge"
    found = settings.load(environ={})
    assert found.state_file == state / "alerts.json"
    assert found.ledger_file == state / "items.json"
    assert found.routes_file == tmp_path / ".config" / "slackbridge" / "routes.toml"
    xdg = settings.load(environ={"XDG_STATE_HOME": "/x", "XDG_CONFIG_HOME": "relative"})
    assert xdg.ledger_file == Path("/x/slackbridge/items.json")
    assert xdg.state_file == found.state_file and xdg.routes_file == found.routes_file


def config_file(tmp_path: Path, text: str) -> dict[str, str]:
    file = tmp_path / "config.toml"
    file.write_text(text)
    return {"GATEWAY_CONFIG": str(file)}


def test_the_file_is_below_the_environment_and_above_the_default(tmp_path: Path) -> None:
    env = config_file(tmp_path, 'wait = 5\nbad = 1\n[control_channels]\nchat = "C9"\n')
    found = settings.load(environ=env)
    assert found["wait"] == 5 and found.control_channel("chat") == "C9"
    assert any("'bad'" in w for w in found.warnings)
    assert settings.load(environ={**env, "GATEWAY_WAIT": "7"})["wait"] == 7
    assert settings.load({"wait": 9}, {**env, "GATEWAY_WAIT": "7"})["wait"] == 9


@pytest.mark.parametrize("name", ["WAIT", "DRAIN_SECONDS", "DEDUP_MAX"])
def test_a_bad_value_is_refused_naming_it(name: str) -> None:
    for raw in ("0", "soon"):
        with pytest.raises(ConfigError, match=f"GATEWAY_{name}"):
            settings.load(environ={f"GATEWAY_{name}": raw})


def test_the_template_uncommented_is_the_defaults(tmp_path: Path) -> None:
    """Rule: copying the template must not configure anything by itself."""
    lines = [
        line[2:]
        for line in PRODUCT.example().splitlines()
        if line.startswith("# ") and " = " in line and tomllib_ok(line[2:])
    ]
    found = settings.load(environ=config_file(tmp_path, "\n".join(lines)))
    plain = settings.load(environ={})
    assert len(lines) == len(PRODUCT.settings)
    for setting in PRODUCT.settings:
        assert (found[setting.key] or None) == (plain[setting.key] or None), setting.key
    assert found.warnings == ()


def tomllib_ok(line: str) -> bool:
    try:
        return len(tomllib.loads(line)) == 1
    except tomllib.TOMLDecodeError:
        return False


# --- the sentences ------------------------------------------------------------------
def test_a_sentence_is_replaceable_from_the_file(tmp_path: Path) -> None:
    env = config_file(tmp_path, '[messages]\nnot_found = "No such session: {sid}"\nodd = "x"\n')
    found = settings.load(environ=env)
    assert found.texts("not_found", sid="a") == "No such session: a"
    assert found.texts("usage") == texts.DEFAULTS["usage"]
    assert any("'odd'" in w for w in found.warnings)


@pytest.mark.parametrize(
    "line", ['not_found = "{nobody}"', 'not_found = "{"', "not_found = 3", 'usage = "{sid}"']
)
def test_a_template_that_would_fail_later_is_refused_now(tmp_path: Path, line: str) -> None:
    with pytest.raises(ConfigError, match="messages"):
        settings.load(environ=config_file(tmp_path, f"[messages]\n{line}\n"))
