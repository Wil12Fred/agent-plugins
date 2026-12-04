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
def test_dotdot_is_refused(tmp_root: dict[str, str], target: str) -> None:
    """Rule: no `..` component, whatever it would resolve to."""
    root = _root(tmp_root)
    with pytest.raises(ValidationError, match="not allowed"):
        scratch.plan(str(root / target), root)


@pytest.mark.parametrize("up", ["session root", "tasks"])
def test_the_session_root_and_tasks_are_outside(tmp_root: dict[str, str], up: str) -> None:
    """Rule: the session root and `tasks/` (subagent output) are never deletable."""
    root = _root(tmp_root)
    target = root.parent if up == "session root" else root.parent / "tasks"
    with pytest.raises(GuardError, match="outside"):
        scratch.plan(str(target), root)


def test_a_link_to_a_folder_outside_does_not_reach_it(
    tmp_root: dict[str, str], tmp_path: Path
) -> None:
    """Rule: a path through a linked folder resolves outside, so it is refused."""
    root = _root(tmp_root)
    outside = tmp_path / "work"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (root / "linkdir").symlink_to(outside)
    with pytest.raises(GuardError, match="outside"):
        scratch.plan(str(root / "linkdir" / "keep.txt"), root)
    assert (outside / "keep.txt").exists()


def test_another_sessions_folder_by_absolute_path_is_refused(
    tmp_root: dict[str, str],
) -> None:
    """Rule: never another session's scratchpad."""
    root = _root(tmp_root)
    other = root.parents[1] / "other-session" / "scratchpad"
    with pytest.raises(GuardError, match="outside"):
        scratch.plan(str(other), root)


def test_globs_are_refused(tmp_root: dict[str, str]) -> None:
    """Rule: one literal path per call."""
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
    """Rule: outside a session there is no "own" scratchpad."""
    with pytest.raises(ConfigError, match="CLAUDE_CODE_SESSION_ID"):
        scratch.scratchpad({k: v for k, v in tmp_root.items() if k != "CLAUDE_CODE_SESSION_ID"})


def test_an_unknown_session_has_no_scratchpad(tmp_root: dict[str, str]) -> None:
    """Rule: the newer s/<number>/ layout names no session, so it is not guessed."""
    with pytest.raises(NotFoundError):
        scratch.scratchpad(tmp_root | {"CLAUDE_CODE_SESSION_ID": "deadbeef-0000"})


@pytest.mark.parametrize("sid", ["*", "1111*", "[0-9]*", "../x"])
def test_a_session_id_with_glob_or_path_characters_is_refused(
    tmp_root: dict[str, str], sid: str
) -> None:
    """Rule: `*` as an id would match another session's folder."""
    with pytest.raises(ValidationError, match="not a session id"):
        scratch.scratchpad(tmp_root | {"CLAUDE_CODE_SESSION_ID": sid})


def test_a_scratchpad_that_is_a_symlink_is_refused(
    tmp_root: dict[str, str], tmp_path: Path
) -> None:
    """Rule: a linked scratchpad would make "empty it" empty the link's target."""
    root = _root(tmp_root)
    real = tmp_path / "elsewhere"
    root.rename(real)
    root.symlink_to(real)
    with pytest.raises(GuardError, match="symlink"):
        scratch.scratchpad(tmp_root)


def test_a_fifo_is_unlinked(tmp_root: dict[str, str]) -> None:
    """Rule: special files are removed like files, not handed to rmtree."""
    import os

    root = _root(tmp_root)
    os.mkfifo(root / "pipe")
    scratch.apply(scratch.plan(str(root), root))
    assert list(root.iterdir()) == []


def test_a_folder_swapped_for_a_link_after_planning_is_not_followed(
    tmp_root: dict[str, str], tmp_path: Path
) -> None:
    """Rule: plan and delete are separate steps; a swap in between must not reach outside."""
    import shutil

    root = _root(tmp_root)
    (root / "a" / "b").mkdir(parents=True)
    chosen = scratch.plan(str(root / "a" / "b"), root)
    outside = tmp_path / "work"
    (outside / "b").mkdir(parents=True)
    (outside / "b" / "keep.txt").write_text("keep")
    shutil.rmtree(root / "a")
    (root / "a").symlink_to(outside)
    deleted, failed = scratch.apply(chosen)
    assert deleted == [] and "symlink" in failed[0]
    assert (outside / "b" / "keep.txt").exists()


def test_brackets_and_braces_are_ordinary_names(tmp_root: dict[str, str]) -> None:
    """Control for the glob refusal: `report[1].txt` is a literal file name."""
    root = _root(tmp_root)
    (root / "report[1].txt").write_text("x")
    deleted, _ = scratch.apply(scratch.plan(str(root / "report[1].txt"), root))
    assert deleted == [str(root / "report[1].txt")]


def test_the_newer_numbered_layout_is_not_attributed(tmp_root: dict[str, str]) -> None:
    """Rule: <claude tmp>/s/<number>/scratchpad names no session, so it is never chosen."""
    base = Path(tmp_root["CLAUDE_CODE_TMPDIR"]) / f"claude-{__import__('os').getuid()}"
    (base / "s" / "123" / "scratchpad").mkdir(parents=True)
    with pytest.raises(NotFoundError):
        scratch.scratchpad(tmp_root | {"CLAUDE_CODE_SESSION_ID": "deadbeef-0000"})
    assert scratch.scratchpad(tmp_root).parent.name == SID


def test_the_command_rehearses_without_confirm(
    tmp_root: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: a write — without --confirm-prod-write nothing is deleted."""
    import json

    from typer.testing import CliRunner

    from claude_sessions import cli

    for key, value in tmp_root.items():
        monkeypatch.setenv(key, value)
    root = _root(tmp_root)
    dry = CliRunner().invoke(
        cli.app, ["--json", "scratch-clean", str(root / "note.txt"), "--dry-run"]
    )
    assert json.loads(dry.stdout)["data"]["dry_run"] is True
    assert (root / "note.txt").exists()
    real = CliRunner().invoke(
        cli.app, ["--json", "scratch-clean", str(root / "note.txt"), "--confirm-prod-write"]
    )
    assert json.loads(real.stdout)["data"]["deleted"] == [str(root / "note.txt")]
    assert not (root / "note.txt").exists()


def test_a_target_already_gone_counts_as_deleted(tmp_root: dict[str, str]) -> None:
    """Rule: something else removing a target mid-run is not a crash."""
    import shutil

    root = _root(tmp_root)
    chosen = scratch.plan(str(root), root)
    shutil.rmtree(root / "run")
    _, failed = scratch.apply(chosen)
    assert failed == [] and list(root.iterdir()) == []
