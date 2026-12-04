"""Configuration: precedence, old names, the sentences, and where the files are."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from opscore.errors import ConfigError

from agent_sessions import settings, texts
from agent_sessions.legacy import SCOPED
from agent_sessions.settings import NOBODY, PRODUCT, load


@pytest.mark.parametrize(
    ("key", "name", "raw", "value"),
    [
        ("control_channels", "SLACK_CHANNEL_ID", "C1", {"slack": "C1"}),
        ("allowed_users", "SLACK_ALLOWED_USER_IDS", "U1, U2", ("slack=U1", "slack=U2")),
        ("allowed_users", "SLACK_PRIVATE_USER_ID", "U1", ("slack=U1",)),
        ("mention_user", "SLACK_PRIVATE_USER_ID", "U1", "slack=U1"),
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
    assert (
        row["deprecated"] == f"use AGENT_SESSIONS_{key.upper()}" and row["source"] == f"env {name}"
    )
    new = settings.load(environ={name: "ignored", f"AGENT_SESSIONS_{key.upper()}": raw})
    # The new name wins; only the old one's ids are one channel's.
    assert new[key] == (value if key not in SCOPED else settings.load({key: raw}, {})[key])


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
    return {"AGENT_SESSIONS_CONFIG": str(file)}


def test_the_file_is_below_the_environment_and_above_the_default(tmp_path: Path) -> None:
    env = config_file(tmp_path, 'wait = 5\nbad = 1\n[control_channels]\nchat = "C9"\n')
    found = settings.load(environ=env)
    assert found["wait"] == 5 and found.control_channel("chat") == "C9"
    assert any("'bad'" in w for w in found.warnings)
    assert settings.load(environ={**env, "AGENT_SESSIONS_WAIT": "7"})["wait"] == 7
    assert settings.load({"wait": 9}, {**env, "AGENT_SESSIONS_WAIT": "7"})["wait"] == 9


@pytest.mark.parametrize("name", ["WAIT", "DRAIN_SECONDS", "DEDUP_MAX"])
def test_a_bad_value_is_refused_naming_it(name: str) -> None:
    for raw in ("0", "soon"):
        with pytest.raises(ConfigError, match=f"AGENT_SESSIONS_{name}"):
            settings.load(environ={f"AGENT_SESSIONS_{name}": raw})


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


def test_what_the_old_names_hold_is_one_channels_only() -> None:
    """Rule: an id of one service is nobody in another, and a list written to close that one
    does not open the rest. Control: the same values under the current names are everybody's."""
    old = load(
        {},
        {"SLACK_CHANNEL_ID": "C1", "SLACK_ALLOWED_USER_IDS": "U1", "SLACK_PRIVATE_USER_ID": "U1"},
    )
    assert (old.control_channel("slack"), old.control_channel("chat")) == ("C1", "")
    assert old.allowed("slack") == {"U1"} and old.allowed("chat") == NOBODY
    assert (old.mention_user("slack"), old.mention_user("chat")) == ("U1", "")
    now = load(
        {},
        {
            "AGENT_SESSIONS_CONTROL_CHANNELS": "C1",
            "AGENT_SESSIONS_ALLOWED_USERS": "U1,chat=U2",
            "AGENT_SESSIONS_MENTION_USER": "U1",
        },
    )
    assert now.control_channel("chat") == "C1" and now.mention_user("chat") == "U1"
    assert now.allowed("slack") == {"U1"} and now.allowed("chat") == {"U1", "U2"}
    assert load({}, {}).allowed("chat") == frozenset()


def test_nobody_is_trusted_by_a_list_that_names_nobody_here() -> None:
    from agent_sessions.access import is_trusted
    from agent_sessions.ports import Message

    for author in ("U1", "", "x"):
        assert not is_trusted(Message("C", "1", "1", author, "x"), NOBODY)


def test_the_environment_is_in_no_repr() -> None:
    """Rule: it holds every credential of the process."""
    assert "xoxb-secret" not in repr(load({}, {"SLACK_BOT_TOKEN": "xoxb-secret"}))


def test_a_variable_under_the_name_before_the_rename_still_works() -> None:
    """Rule: the package was called gateway; GATEWAY_<KEY> keeps working and says what replaces
    it, and the new name wins when both are set."""
    found = settings.load(environ={"GATEWAY_WAIT": "7"})
    row = next(r for r in found.show() if r["key"] == "wait")
    assert found["wait"] == 7 and row["deprecated"] == "use AGENT_SESSIONS_WAIT"
    both = settings.load(environ={"GATEWAY_WAIT": "7", "AGENT_SESSIONS_WAIT": "9"})
    assert both["wait"] == 9


def test_a_config_file_only_the_old_name_finds_is_refused(tmp_path: Path) -> None:
    """Rule: a file under the old name is not silently ignored. Ignoring it would run on the
    defaults and look configured, so the start stops and says where to move it."""
    xdg = {"XDG_CONFIG_HOME": str(tmp_path)}
    (tmp_path / "gateway").mkdir()
    (tmp_path / "gateway" / "config.toml").write_text("wait = 5\n")
    with pytest.raises(ConfigError, match="no longer read") as raised:
        settings.load(environ=xdg)
    assert "agent-sessions/config.toml" in (raised.value.detail or "")
    # Control: once the new file exists, it is the one read and the old one is not an error.
    (tmp_path / "agent-sessions").mkdir()
    (tmp_path / "agent-sessions" / "config.toml").write_text("wait = 6\n")
    assert settings.load(environ=xdg)["wait"] == 6


def test_the_old_config_variable_alone_is_refused(tmp_path: Path) -> None:
    """Rule: GATEWAY_CONFIG set and AGENT_SESSIONS_CONFIG not is refused, naming the rename."""
    file = tmp_path / "c.toml"
    file.write_text("wait = 5\n")
    with pytest.raises(ConfigError, match="GATEWAY_CONFIG is set"):
        settings.load(environ={"GATEWAY_CONFIG": str(file), "XDG_CONFIG_HOME": str(tmp_path)})
    # Control: the new variable set is read, whatever the old one says.
    env = {"GATEWAY_CONFIG": "/nowhere", "AGENT_SESSIONS_CONFIG": str(file)}
    assert settings.load(environ=env)["wait"] == 5


def test_the_old_name_ranks_right_below_the_new_one() -> None:
    """Rule: before the rename GATEWAY_<KEY> was the primary name and beat the older one-channel
    names (SLACKBRIDGE_BIN, SLACK_CHANNEL_ID). Moved to an alias, it must still beat them."""
    found = settings.load(environ={"GATEWAY_COMMAND": "/new", "SLACKBRIDGE_BIN": "/old"})
    assert found["command"] == "/new"
    # Control: the one-channel name alone is still read.
    assert settings.load(environ={"SLACKBRIDGE_BIN": "/old"})["command"] == "/old"


def test_what_the_old_name_holds_is_for_every_channel() -> None:
    """Rule: only the one-channel names (SLACK_*) are scoped to that channel. GATEWAY_<KEY> was
    every channel's: a bare id there is still for all of them. Found when GATEWAY_* became an
    alias and a non-Slack channel lost its control channel and its allowlist."""
    env = {
        "GATEWAY_CONTROL_CHANNELS": "C1",
        "GATEWAY_ALLOWED_USERS": "U1",
        "GATEWAY_MENTION_USER": "U2",
    }
    found = settings.load(environ=env)
    assert found.control_channel("chat") == "C1" and "U1" in found.allowed("chat")
    assert found.mention_user("chat") == "U2"
    # Control: the one-channel name is still scoped to its channel.
    old = settings.load(environ={"SLACK_CHANNEL_ID": "C1"})
    assert old.control_channel("slack") == "C1" and old.control_channel("chat") == ""


def test_another_programs_file_under_the_old_name_is_left_alone(tmp_path: Path) -> None:
    """Rule: ``gateway`` is a common directory name. A file there that holds none of this
    package's keys is another program's, and must not stop the start."""
    (tmp_path / "gateway").mkdir()
    (tmp_path / "gateway" / "config.toml").write_text('listen = ":8080"\n')
    assert settings.load(environ={"XDG_CONFIG_HOME": str(tmp_path)})["wait"] is not None


def test_a_leftover_old_variable_does_not_stop_a_moved_config(tmp_path: Path) -> None:
    """Rule: once the file is at the new default location, a GATEWAY_CONFIG still exported by a
    shell profile is not an error: the new file is the one in use."""
    (tmp_path / "agent-sessions").mkdir()
    (tmp_path / "agent-sessions" / "config.toml").write_text("wait = 4\n")
    env = {"XDG_CONFIG_HOME": str(tmp_path), "GATEWAY_CONFIG": str(tmp_path / "old.toml")}
    assert settings.load(environ=env)["wait"] == 4
