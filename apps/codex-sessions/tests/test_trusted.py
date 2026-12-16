"""Only the folders Codex was told to trust, and that are still there."""

from __future__ import annotations

from pathlib import Path

from codex_sessions import config, trusted


def test_only_what_was_trusted_and_exists(tmp_path: Path) -> None:
    yes, no = tmp_path / "yes", tmp_path / "no"
    yes.mkdir()
    no.mkdir()
    home = config.current().home
    home.mkdir(parents=True, exist_ok=True)
    levels = {yes: "trusted", no: "untrusted", tmp_path / "gone": "trusted"}
    text = "".join(f'[projects."{p}"]\ntrust_level = "{v}"\n' for p, v in levels.items())
    (home / "config.toml").write_text(text)
    assert trusted.folders() == [str(yes)]
    (home / "config.toml").write_text("broken [")
    assert trusted.folders() == []
