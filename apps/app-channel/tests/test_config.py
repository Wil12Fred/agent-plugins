"""No default port, no default key, loopback only: each refusal names what fixes it."""

from __future__ import annotations

import pytest
from opscore.errors import ConfigError

from app_channel import config


def test_no_port_is_refused_naming_the_variable() -> None:
    with pytest.raises(ConfigError, match="APP_CHANNEL_PORT"):
        config.require_port(config.load(environ={}))
    assert config.require_port(config.load(environ={"APP_CHANNEL_PORT": "8800"})) == 8800


def test_no_key_is_refused_naming_the_variable() -> None:
    found = config.load(environ={"APP_CHANNEL_KEY_ENV": "MY_CHANNEL_KEY"})
    with pytest.raises(ConfigError, match="MY_CHANNEL_KEY"):
        config.require_key(found, environ={})
    assert config.require_key(found, environ={"MY_CHANNEL_KEY": "k"}) == "k"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.test"])
def test_an_address_off_loopback_is_refused(host: str) -> None:
    with pytest.raises(ConfigError, match="loopback"):
        config.require_loopback(config.load(environ={"APP_CHANNEL_HOST": host}))


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_loopback_is_accepted(host: str) -> None:
    assert config.require_loopback(config.load(environ={"APP_CHANNEL_HOST": host}))
