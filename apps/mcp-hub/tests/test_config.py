"""What the service is configured with."""

from __future__ import annotations

import pytest
from opscore.errors import ConfigError

from mcphub import config


def test_defaults_keep_it_on_loopback() -> None:
    found = config.load(environ={})
    assert (found.host, found.port, found.only) == ("127.0.0.1", 8766, ())


@pytest.mark.parametrize("given", [9000, "9000"])
def test_a_port_from_an_option_or_the_environment(given: object) -> None:
    assert config.load(options={"port": given}).port == 9000
    assert config.load(environ={"MCPHUB_PORT": "9000"}).port == 9000


@pytest.mark.parametrize("bad", [0, "70000", "x", ""])
def test_a_port_that_is_not_one_is_refused(bad: object) -> None:
    with pytest.raises(ConfigError):
        config.load(options={"port": bad})


def test_only_takes_several_names() -> None:
    assert config.load(environ={"MCPHUB_ONLY": "jira slack"}).only == ("jira", "slack")
