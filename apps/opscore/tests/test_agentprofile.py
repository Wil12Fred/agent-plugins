"""An agent profile is read once, refused when incomplete, and never guesses a server."""

from __future__ import annotations

from pathlib import Path

import pytest

from opscore import agentprofile
from opscore.errors import ConfigError


def _agent(tmp_path: Path, toml: str, prompt: str = "You review.") -> Path:
    folder = tmp_path / "reviewer"
    folder.mkdir()
    (folder / "agent.toml").write_text(toml, encoding="utf-8")
    (folder / "prompt.md").write_text(prompt, encoding="utf-8")
    return folder


FULL = """
name = "reviewer"
description = "Reviews changes."
skills = ["reviewing", "reviewing"]
mcp_servers = ["tracker"]
[mcp_servers_inline.scratch]
command = "srv"
args = ["mcp"]
[claude]
model = "opus"
[codex]
model = "m"
"""


def test_a_full_profile_loads(tmp_path: Path) -> None:
    profile, warnings = agentprofile.load(_agent(tmp_path, FULL))
    assert (profile.name, profile.prompt, profile.skills) == (
        "reviewer",
        "You review.",
        ("reviewing",),
    )
    assert profile.engine("claude") == {"model": "opus"} and profile.engine("other") == {}
    assert profile.inline_servers["scratch"].as_dict() == {
        "type": "stdio",
        "command": "srv",
        "args": ["mcp"],
    }
    assert warnings == []


def test_rule_a_capability_the_deployment_does_not_map_is_refused(tmp_path: Path) -> None:
    """Rule: an agent started without the server it was written for answers as if that server
    had nothing — so a missing capability is a refusal naming it, never an empty server."""
    profile, _ = agentprofile.load(_agent(tmp_path, FULL))
    with pytest.raises(ConfigError, match="tracker"):
        profile.mcp_servers({})
    mapped = profile.mcp_servers({"tracker": agentprofile.McpServer(url="http://t/mcp")})
    assert set(mapped) == {"tracker", "scratch"}


@pytest.mark.parametrize(
    ("toml", "match"),
    [
        ('name = "Bad Name"\ndescription = "d"\n', "name"),
        ('name = "ok"\n', "description"),
        ('name = "ok"\ndescription = "d"\nprompt = "missing.md"\n', "does not exist"),
        ('name = "ok"\ndescription = "d"\nskills = "one"\n', "skills"),
        ('name = "ok"\ndescription = "d"\n[mcp_servers_inline.x]\nurl = 3\n', "MCP server"),
        ('name = "ok"\ndescription = "d"\n[claude', "not valid TOML"),
    ],
)
def test_an_incomplete_profile_is_refused_naming_the_piece(
    tmp_path: Path, toml: str, match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        agentprofile.load(_agent(tmp_path, toml))


def test_an_empty_prompt_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="empty"):
        agentprofile.load(_agent(tmp_path, 'name = "ok"\ndescription = "d"\n', prompt="  \n"))


def test_unknown_keys_warn_rather_than_fail(tmp_path: Path) -> None:
    """A typo must not take a worker down, and must not go unnoticed."""
    _, warnings = agentprofile.load(_agent(tmp_path, 'name = "ok"\ndescription = "d"\nmodle = 1\n'))
    assert warnings and "modle" in warnings[0]


def test_server_forms() -> None:
    assert agentprofile.server("http://x/mcp", "w").as_dict() == {
        "type": "http",
        "url": "http://x/mcp",
    }
    with pytest.raises(ConfigError):
        agentprofile.server({"url": "http://x", "command": "c"}, "w")


def test_rule_a_servers_env_and_headers_reach_it_and_unknown_keys_are_refused() -> None:
    """Rule: a token in `env` or a header must reach the server — dropping it starts a server
    that answers empty. A key the format does not know is refused, not dropped."""
    stdio = agentprofile.server({"command": "c", "env": {"TOKEN": "t"}}, "w").as_dict()
    http = agentprofile.server({"url": "http://x", "headers": {"A": "b"}}, "w").as_dict()
    assert stdio["env"] == {"TOKEN": "t"} and http["headers"] == {"A": "b"}
    with pytest.raises(ConfigError, match="unknown MCP server key"):
        agentprofile.server({"url": "http://x", "timeout": 3}, "w")


@pytest.mark.parametrize("name", ["code.search", "two words", "1st"])
def test_rule_a_server_name_that_would_split_a_key_is_refused(name: str) -> None:
    """Rule: the name becomes `mcp__<name>__` and Codex's `mcp_servers.<name>.url`; a dot or a
    space would make it another server. Control: `code_search` is accepted."""
    with pytest.raises(ConfigError, match="MCP server name"):
        agentprofile.servers({name: "http://x"}, "w")
    assert list(agentprofile.servers({"code_search": "http://x"}, "w")) == ["code_search"]


def test_rule_talks_to_names_agents_or_any(tmp_path: Path) -> None:
    """Rule: `talks_to` lists agent names or "*"; anything else is refused, and empty is none."""
    from opscore import agentprofile as ap

    def write(extra: str) -> Path:
        folder = tmp_path / "a"
        folder.mkdir(exist_ok=True)
        (folder / "agent.toml").write_text(f'name = "a"\ndescription = "d"\n{extra}')
        (folder / "prompt.md").write_text("p")
        return folder

    some, _ = ap.load(write('talks_to = ["b", "c-d"]\n'))
    assert some.may_talk_to("b") and not some.may_talk_to("e")
    anyone, _ = ap.load(write('talks_to = ["*"]\n'))
    assert anyone.may_talk_to("e")
    nobody, _ = ap.load(write(""))
    assert not nobody.may_talk_to("b")
    with pytest.raises(ConfigError, match="not an agent name"):
        ap.load(write('talks_to = ["Bad Name"]\n'))
