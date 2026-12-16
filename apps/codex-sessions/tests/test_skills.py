"""Which skills a Codex session in a folder can be asked for by name."""

from __future__ import annotations

from pathlib import Path

from codex_sessions import choices, config, drive, skills


def _skill(folder: Path, name: str) -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\ndescription: about {name}\n---\n")


def test_its_own_the_projects_and_those_of_the_plugins_that_are_on(tmp_path: Path) -> None:
    home = config.current().home
    home.mkdir(parents=True, exist_ok=True)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    _skill(home / "skills" / ".system", "shipped")
    _skill(repo / ".agents" / "skills", "ours")
    _skill(home / "plugins" / "cache" / "market" / "ops" / "1" / "skills", "deploy")
    _skill(home / "plugins" / "cache" / "market" / "more" / "1" / "skills", "other")
    (home / "config.toml").write_text(
        '[plugins."ops@market"]\nenabled = true\n[plugins."more@market"]\nenabled = false\n'
    )
    assert {s["call"] for s in skills.available(repo)} >= {"$shipped", "$ours", "$ops:deploy"}
    assert "$more:other" not in {s["call"] for s in skills.available(repo)}


def test_the_model_goes_before_the_prompt() -> None:
    """Rule: after ``--`` everything is the prompt."""
    command = drive._command("resume", "--all", *drive._model("small"), prompt=["sid", "hi"])
    assert command.index("--model") < command.index("--")
    assert drive._model("") == []


def test_the_default_is_the_projects_before_the_persons(tmp_path: Path) -> None:
    home = config.current().home
    home.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".codex").mkdir(exist_ok=True)
    (home / "config.toml").write_text('model = "one"\n')
    assert choices.default(tmp_path) == "one"
    (tmp_path / ".codex" / "config.toml").write_text('model = "two"\n')
    assert choices.default(tmp_path) == "two"
