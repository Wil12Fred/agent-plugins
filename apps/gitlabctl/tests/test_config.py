"""Where the host, the token and a project's own values come from: no defaults, named fixes."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import TOKEN
from opscore.errors import ConfigError

from gitlabctl import config, project


@pytest.mark.parametrize("variable", ["GITLAB_HOST", "GITLAB_TOKEN"])
def test_rule_nothing_has_a_default_and_the_error_names_the_variable(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """A guessed host answers "not found" for a project that exists elsewhere."""
    monkeypatch.delenv(variable)
    with pytest.raises(ConfigError) as caught:
        config.load()
    assert variable in caught.value.message


def test_control_a_bare_host_is_read_as_https() -> None:
    found = config.load()
    assert found.base_url == "https://gitlab.example.com" and found.token == TOKEN


def test_a_service_can_name_its_existing_token_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a service can select a named credential without copying it or falling back."""
    monkeypatch.setenv("GITLAB_TOKEN_ENV", "TEAM_TOKEN_FOR_TEST")
    monkeypatch.setenv("TEAM_TOKEN_FOR_TEST", "another-test-token")
    assert config.load().token == "another-test-token"
    monkeypatch.delenv("TEAM_TOKEN_FOR_TEST")
    with pytest.raises(ConfigError, match="GITLAB_TOKEN_ENV"):
        config.load()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("gitlab.example.com", "https://gitlab.example.com"),
        ("https://GitLab.Example.com/", "https://gitlab.example.com"),
        ("http://localhost:8080", "http://localhost:8080"),
    ],
)
def test_control_hosts_that_are_accepted(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: str
) -> None:
    monkeypatch.setenv("GITLAB_HOST", raw)
    assert config.base_url() == expected


@pytest.mark.parametrize(
    "raw",
    [
        "https://gitlab.example.com/api/v4",  # a path: the API prefix is ours to add
        "https://user:pw@gitlab.example.com",
        "http://gitlab.example.com",  # the token in clear across the network
        "ftp://gitlab.example.com",
    ],
)
def test_rule_a_host_is_a_host_over_https(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("GITLAB_HOST", raw)
    with pytest.raises(ConfigError):
        config.base_url()


def test_rule_the_token_is_never_in_the_repr() -> None:
    assert TOKEN not in repr(config.load()) and TOKEN not in str(config.load())


def test_rule_the_project_file_holds_names_not_where_the_token_goes(tmp_path: Path) -> None:
    """`.gitlabctl.toml` gives groups, a workspace and a ticket pattern; a host in it is
    refused, because a file in whatever repository you stand in must not redirect the token."""
    good = tmp_path / "good.toml"
    good.write_text(
        '[repos]\ngroups = ["team", "team/sub"]\nworkspace = "~/src"\n'
        '[reviews]\nticket_pattern = "[A-Z]+-[0-9]+"\n'
    )
    found = project.load(good)
    assert found.groups == ("team", "team/sub") and found.workspace == "~/src"
    assert found.ticket_pattern == "[A-Z]+-[0-9]+"
    for text in (
        '[gitlab]\nhost = "gitlab.example.com"\n',
        '[repos]\nhost = "gitlab.example.com"\n',
        "[repos]\ngroups = 'team'\n",
        '[reviews]\nticket_pattern = ""\n',
        "not toml [",
    ):
        bad = tmp_path / "bad.toml"
        bad.write_text(text)
        with pytest.raises(ConfigError):
            project.load(bad)


def test_rule_no_file_is_no_values_and_a_named_file_must_exist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert project.load() == project.Project()
    monkeypatch.setenv("GITLABCTL_CONFIG", str(tmp_path / "missing.toml"))
    with pytest.raises(ConfigError):
        project.load()
    (tmp_path / "here.toml").write_text('[repos]\ngroups = ["team"]\n')
    monkeypatch.setenv("GITLABCTL_CONFIG", str(tmp_path / "here.toml"))
    assert project.load().groups == ("team",)
