"""`claude-sessions scratch-clean` — a session deletes only from its own scratchpad.

It replaces a per-project script a worker used because `rm` is denied to it: the guards
below are the whole reason it exists, so each one is a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError

from claude_sessions import scratch

SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def tmp_root(tmp_path: Path) -> dict[str, str]:
    """A Claude tmp tree with this session's scratchpad and another session's."""
    base = tmp_path / f"claude-{__import__('os').getuid()}" / "-some-project"
    (base / SID / "scratchpad" / "run").mkdir(parents=True)
    (base / SID / "scratchpad" / "run" / "big.log").write_text("x" * 10)
    (base / SID / "scratchpad" / "note.txt").write_text("hola")
    (base / SID / "tasks").mkdir()
    (base / "other-session" / "scratchpad").mkdir(parents=True)
    return {"CLAUDE_CODE_TMPDIR": str(tmp_path), "CLAUDE_CODE_SESSION_ID": SID}


def _root(env: dict[str, str]) -> Path:
    return scratch.scratchpad(env)


def test_a_file_in_the_own_scratchpad_is_deleted(tmp_root: dict[str, str]) -> None:
    """Control: the one thing it is for."""
    root = _root(tmp_root)
    chosen = scratch.plan(str(root / "run"), root)
    assert chosen.bytes == 10
    scratch.apply(chosen)
    assert not (root / "run").exists() and (root / "note.txt").exists()


def test_the_scratchpad_itself_is_emptied_and_kept(tmp_root: dict[str, str]) -> None:
    """Rule: the harness expects the folder to exist."""
    root = _root(tmp_root)
    scratch.apply(scratch.plan(str(root), root))
    assert root.is_dir() and list(root.iterdir()) == []


@pytest.mark.parametrize("target", ["..", "../tasks", "../../other-session/scratchpad"])
def test_nothing_outside_the_own_scratchpad(tmp_root: dict[str, str], target: str) -> None:
    """Rule: not the session root, not tasks/, not another session's folder."""
    root = _root(tmp_root)
    with pytest.raises((ValidationError, GuardError)):
        scratch.plan(str(root / target), root)


def test_another_sessions_folder_by_absolute_path_is_refused(
    tmp_root: dict[str, str],
) -> None:
    root = _root(tmp_root)
    other = root.parents[1] / "other-session" / "scratchpad"
    with pytest.raises(GuardError, match="outside"):
        scratch.plan(str(other), root)


def test_globs_are_refused(tmp_root: dict[str, str]) -> None:
    root = _root(tmp_root)
    with pytest.raises(ValidationError, match="glob"):
        scratch.plan(str(root / "*"), root)


def test_a_symlink_is_removed_as_a_link_never_followed(
    tmp_root: dict[str, str], tmp_path: Path
) -> None:
    """Rule: a link inside pointing outside deletes the link, not its target."""
    root = _root(tmp_root)
    outside = tmp_path / "keep.txt"
    outside.write_text("keep")
    (root / "link").symlink_to(outside)
    scratch.apply(scratch.plan(str(root / "link"), root))
    assert not (root / "link").is_symlink() and outside.read_text() == "keep"


def test_without_a_session_id_it_refuses(tmp_root: dict[str, str]) -> None:
    with pytest.raises(ConfigError, match="CLAUDE_CODE_SESSION_ID"):
        scratch.scratchpad({k: v for k, v in tmp_root.items() if k != "CLAUDE_CODE_SESSION_ID"})


def test_an_unknown_session_has_no_scratchpad(tmp_root: dict[str, str]) -> None:
    with pytest.raises(NotFoundError):
        scratch.scratchpad(tmp_root | {"CLAUDE_CODE_SESSION_ID": "nobody"})
