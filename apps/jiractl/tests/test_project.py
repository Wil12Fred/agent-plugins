"""`.jiractl.toml`: a project's aliases and saved queries, and what it may not decide."""

from __future__ import annotations

from pathlib import Path

import pytest
from opscore.errors import ConfigError, ValidationError

from jiractl import mentions, project

TOML = """
[aliases.support]
account_id = "acc-1"
name = "@Support"

[profiles.mine]
jql = "project = PROJ OR project = OTHER"
pending = "status != Done"
order = "updated DESC"
"""


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "names.toml"
    path.write_text(TOML, encoding="utf-8")
    monkeypatch.setenv("JIRACTL_CONFIG", str(path))
    return path


def test_an_alias_resolves_without_asking_jira(config: Path) -> None:
    """Rule: a declared recipient needs no network; its case does not matter."""
    person = mentions.resolve(None, "Support")  # type: ignore[arg-type]
    assert (person.account_id, person.mention_text) == ("acc-1", "@Support")


def test_there_is_no_built_in_alias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the tool knows nobody. One account id shipped in the source once."""
    monkeypatch.delenv("JIRACTL_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").touch()
    assert project.load() == project.Project()


def test_the_file_is_found_at_the_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control for the test above: with the file there, it is read."""
    monkeypatch.delenv("JIRACTL_CONFIG", raising=False)
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / project.FILENAME).write_text(TOML, encoding="utf-8")
    (tmp_path / "deep").mkdir()
    monkeypatch.chdir(tmp_path / "deep")
    assert set(project.load().profiles) == {"mine"}


def test_pending_narrows_the_whole_profile(config: Path) -> None:
    """Rule: the pending clause applies to every OR branch, so the profile is parenthesised."""
    profile = project.load().profile("mine")
    assert profile.build(pending=False) == (
        "project = PROJ OR project = OTHER ORDER BY updated DESC"
    )
    assert profile.build(pending=True) == (
        "(project = PROJ OR project = OTHER) AND (status != Done) ORDER BY updated DESC"
    )


def test_an_unknown_profile_names_the_known_ones(config: Path) -> None:
    with pytest.raises(ValidationError, match="mine"):
        project.load().profile("theirs")


@pytest.mark.parametrize(
    "text",
    [
        'site = "evil.example"',
        "[jira]\nsite = 'evil.example'",
        "[aliases.x]\naccount_id = 3\nname = 'x'",
        "[aliases.x]\nid = 'a'",
        "not toml",
    ],
)
def test_the_file_cannot_set_the_site_or_be_malformed(config: Path, text: str) -> None:
    """Rule: a file in the current repository never decides where a token is sent."""
    config.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        project.load()


def test_a_named_file_that_is_missing_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIRACTL_CONFIG", "/nonexistent/names.toml")
    with pytest.raises(ConfigError, match="JIRACTL_CONFIG"):
        project.load()
