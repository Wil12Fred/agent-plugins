"""Refuse rather than guess: no default port, key, profile or remote bind."""

from __future__ import annotations

from pathlib import Path

import pytest
from opscore.errors import ConfigError

from model_gateway import config


def _file(tmp_path: Path, text: str) -> None:
    target = tmp_path / "xdg-config" / "model-gateway" / "config.toml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def test_serve_refuses_without_a_port(tmp_path: Path) -> None:
    """Rule: there is no default port; the refusal names the flag and the variable.

    The environment names an empty config home: ``{}`` alone fell back to the operator's own
    file, and a machine with a configured gateway turned this red."""
    empty = {"XDG_CONFIG_HOME": str(tmp_path / "empty")}
    with pytest.raises(ConfigError, match="MODEL_GATEWAY_PORT") as caught:
        config.require_port(config.load(environ=empty))
    assert "--port" in caught.value.message


def test_a_port_from_the_server_table_is_used(tmp_path: Path) -> None:
    """Control: `port` under [server] counts, and says where it came from."""
    _file(tmp_path, "[server]\nport = 4140\n")
    found = config.load()
    assert config.require_port(found) == 4140
    assert found.config.values["port"].source.startswith("file ")


def test_the_environment_beats_the_file(tmp_path: Path) -> None:
    """Rule: option -> environment -> file."""
    _file(tmp_path, "[server]\nport = 4140\n")
    assert config.load(environ={"MODEL_GATEWAY_PORT": "5000"})["port"] == 5000
    assert (
        config.load(options={"port": 6000}, environ={"MODEL_GATEWAY_PORT": "5000"})["port"] == 6000
    )


def test_serve_refuses_without_a_key() -> None:
    """Rule: the gateway key is required, always; the error names the variable."""
    with pytest.raises(ConfigError, match="MODEL_GATEWAY_KEY"):
        config.require_key(config.load(environ={}), environ={})


def test_the_key_comes_from_the_variable_key_env_names() -> None:
    """Control: a key in the named variable is accepted."""
    found = config.load(environ={"MODEL_GATEWAY_KEY_ENV": "MY_GW_KEY"})
    assert config.require_key(found, environ={"MY_GW_KEY": "k"}) == "k"
    with pytest.raises(ConfigError, match="MY_GW_KEY"):
        config.require_key(found, environ={"MODEL_GATEWAY_KEY": "k"})


def test_a_non_loopback_address_needs_allow_remote() -> None:
    """Rule: off loopback is refused without --allow-remote, which the error names."""
    found = config.load(environ={"MODEL_GATEWAY_HOST": "0.0.0.0"})
    with pytest.raises(ConfigError, match="--allow-remote"):
        config.require_bind(found)
    allowed = config.load(options={"allow_remote": True}, environ={"MODEL_GATEWAY_HOST": "0.0.0.0"})
    assert config.require_bind(allowed) == "0.0.0.0"


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "localhost"])
def test_loopback_needs_nothing(host: str) -> None:
    """Control: every loopback form binds without the flag."""
    assert config.require_bind(config.load(environ={"MODEL_GATEWAY_HOST": host})) == host


def test_a_profile_needs_a_backend_and_a_model() -> None:
    """Rule: a profile names its backend and model; neither has a default."""
    with pytest.raises(ConfigError, match="backend"):
        config.parse_profile("p", {"model": "m"})
    with pytest.raises(ConfigError, match="model"):
        config.parse_profile("p", {"backend": "b"})


def test_a_profile_keeps_its_backend_options(tmp_path: Path) -> None:
    """Control: tiers and prices are read; other keys go to the backend."""
    _file(
        tmp_path,
        '[profiles.local]\nbackend = "b"\nmodel = "m"\nbase_url_env = "X_URL"\n'
        'tiers = { large = "m-l", small = "m-s" }\n'
        "prices = { input = 1, output = 2 }\n",
    )
    profile = config.load().profiles["local"]
    assert profile.options == {"base_url_env": "X_URL"}
    assert profile.known_models == ("m", "m-l", "m-s")
    assert profile.prices is not None and profile.prices.output == 2.0


def test_a_budget_is_refused_not_ignored() -> None:
    """Rule: there is no daily limit any more. A file that still sets one must not go on
    believing it has it."""
    with pytest.raises(ConfigError, match="no `budget` any more"):
        config.parse_profile("p", {"backend": "b", "model": "m", "budget": {"daily_usd": 1}})


def test_an_unknown_tier_is_refused() -> None:
    """Rule: the client has three tiers; a fourth name is a typo."""
    with pytest.raises(ConfigError, match="tiers"):
        config.parse_profile("p", {"backend": "b", "model": "m", "tiers": {"huge": "x"}})
