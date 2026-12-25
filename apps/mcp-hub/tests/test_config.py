"""What the service is configured with."""

from __future__ import annotations

from pathlib import Path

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


def write(tmp_path: Path, text: str) -> dict[str, str]:
    path = tmp_path / "hub.toml"
    path.write_text(text, encoding="utf-8")
    return {"MCP_HUB_CONFIG": str(path)}


def test_mounts_come_from_the_config_file(tmp_path: Path) -> None:
    """Rule: what a mount serves (a library, an audience) is this machine's, in its config
    file; no file, no mounts."""
    env = write(
        tmp_path,
        '[[mounts]]\nname = "kb-a"\nserver = "books"\n'
        'options = { library = "/x", audience = "a" }\n'
        '[[mounts]]\nname = "kb-b"\nserver = "books"\n',
    )
    assert config.load(environ=env).mounts == (
        config.Mount("kb-a", "books", {"library": "/x", "audience": "a"}),
        config.Mount("kb-b", "books", {}),
    )
    assert config.load(environ={"XDG_CONFIG_HOME": str(tmp_path / "none")}).mounts == ()


@pytest.mark.parametrize(
    "text",
    [
        'mounts = "kb"\n',
        '[[mounts]]\nserver = "books"\n',
        '[[mounts]]\nname = "../kb"\nserver = "books"\n',
        '[[mounts]]\nname = "kb"\n',
        '[[mounts]]\nname = "kb"\nserver = "books"\nlibrary = "/x"\n',
        '[[mounts]]\nname = "kb"\nserver = "books"\noptions = { library = ["/x"] }\n',
    ],
)
def test_a_mount_that_is_not_one_is_refused(tmp_path: Path, text: str) -> None:
    """Rule: a broken mount is an error naming it, not a server quietly missing."""
    with pytest.raises(ConfigError, match="mount"):
        config.load(environ=write(tmp_path, text))
