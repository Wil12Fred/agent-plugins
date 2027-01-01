"""Where audio may go, and how the voice command is read: small things an agent running
bookkit from its help alone ran into."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from bookkit import audio


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_an_out_not_made_yet_is_allowed_when_its_folder_pattern_ignores_it(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gitignore").write_text("audio/\n", encoding="utf-8")
    audio.guard_out(repo / "audio")
    assert not (repo / "audio").exists()


def test_a_tilde_in_the_voice_command_is_the_home_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    argv = audio.tts_command("python3 ~/voice/speak.py --x ~")
    assert argv == ["python3", f"{tmp_path}/voice/speak.py", "--x", str(tmp_path)]
