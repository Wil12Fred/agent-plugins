"""Delete what the calling session left in its own scratchpad — nothing else.

A session may be denied ``rm`` on purpose (a worker in ``dontAsk``) and still need to free
its scratchpad, which lives in ``/tmp`` and so, on many machines, in RAM. This is the one
deletion such a session gets, and the guards are the point:

* the only deletable tree is ``<claude tmp>/<project>/<session id>/scratchpad``, where the
  session id is the caller's own ``CLAUDE_CODE_SESSION_ID`` — never another session's
  folder, never the session root, never ``tasks/`` (the harness keeps subagent output there);
* one path per call, given literally: no glob characters, no ``..`` component;
* the path is resolved and must land inside that scratchpad; a symlink is removed as a link
  (its target is never touched), and only if the link itself is inside the scratchpad;
* passing the scratchpad itself empties it and keeps the directory, which the harness
  expects to exist.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from opscore.errors import ConfigError, GuardError, NotFoundError, ValidationError

GLOB_CHARS = frozenset("*?")
"""Brackets and braces are legal in names and nothing here expands them; `*` and `?` are
refused because a path containing them almost always means a glob the shell did not expand."""
_SID = re.compile(r"[0-9a-fA-F-]{8,64}")


@dataclass(frozen=True)
class Plan:
    """What a clean would remove, and how many bytes that is."""

    scratchpad: Path
    targets: tuple[Path, ...]
    bytes: int

    def as_dict(self) -> dict[str, object]:
        return {
            "scratchpad": str(self.scratchpad),
            "targets": [str(t) for t in self.targets],
            "bytes": self.bytes,
        }


def claude_tmp(environ: Mapping[str, str] | None = None) -> Path:
    """Where Claude Code keeps per-session temporary folders."""
    env = os.environ if environ is None else environ
    override = env.get("CLAUDE_CODE_TMPDIR", "").strip()
    base = Path(override) if override else Path(env.get("TMPDIR", "").strip() or "/tmp")
    return base / f"claude-{os.getuid()}"


def scratchpad(environ: Mapping[str, str] | None = None) -> Path:
    """The calling session's own scratchpad; refuses when it cannot be told apart.

    Only the layout that names the session can be attributed:
    ``<claude tmp>/<project>/<session id>/scratchpad``. Newer Claude Code builds may put a
    scratchpad under ``<claude tmp>/s/<number>/`` instead; nothing there names the session,
    so it is refused rather than guessed.
    """
    env = os.environ if environ is None else environ
    sid = env.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if not sid:
        raise ConfigError(
            "CLAUDE_CODE_SESSION_ID is not set",
            detail="run this from inside the Claude Code session whose scratchpad it is",
        )
    if not _SID.fullmatch(sid):
        raise ValidationError(f"{sid!r} is not a session id")
    base = claude_tmp(env)
    found = sorted(
        project / sid / "scratchpad"
        for project in (base.iterdir() if base.is_dir() else ())
        if (project / sid / "scratchpad").is_dir()
    )
    if not found:
        raise NotFoundError(
            f"session {sid} has no scratchpad under {base}/<project>/{sid}/",
            detail="a scratchpad under s/<number>/ cannot be attributed to a session",
        )
    if len(found) > 1:
        raise GuardError(f"session {sid} has {len(found)} scratchpads; refusing to choose")
    if any(p.is_symlink() for p in (found[0], found[0].parent, found[0].parent.parent)):
        raise GuardError(f"{found[0]} is reached through a symlink; refusing")
    return found[0].resolve()


def _size(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    total = 0
    for dirpath, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            with contextlib.suppress(OSError):
                total += (Path(dirpath) / name).lstat().st_size
    return total


def plan(raw: str, root: Path, cwd: Path | None = None) -> Plan:
    """Check ``raw`` against the guards and say what deleting it would remove."""
    if not raw or GLOB_CHARS & set(raw):
        raise ValidationError(f"{raw!r}: pass one literal path, without glob characters")
    if ".." in Path(raw).parts:
        raise ValidationError(f"{raw!r}: '..' is not allowed")
    given = Path(raw) if Path(raw).is_absolute() else (cwd or Path.cwd()) / raw
    if not given.exists() and not given.is_symlink():
        raise NotFoundError(f"{given} does not exist")
    # A symlink is judged by where the LINK lives (it is unlinked, never followed).
    where = given.parent.resolve() / given.name if given.is_symlink() else given.resolve()
    if where != root and root not in where.parents:
        raise GuardError(f"{given} is outside this session's scratchpad ({root}); refusing")
    targets = tuple(sorted(root.iterdir())) if where == root else (where,)
    return Plan(root, targets, sum(_size(t) for t in targets))


def _through_link(target: Path, root: Path) -> bool:
    """Whether a folder between ``root`` and ``target`` is (now) a symlink."""
    return any(p.is_symlink() for p in target.parents if root in p.parents)


def apply(chosen: Plan) -> tuple[list[str], list[str]]:
    """Delete the plan's targets; returns what was deleted and what could not be.

    Each target is re-checked just before it goes: a folder on its path swapped for a link
    since :func:`plan` would make ``rmtree`` delete outside the scratchpad.
    """
    deleted: list[str] = []
    failed: list[str] = []
    for target in chosen.targets:
        if _through_link(target, chosen.scratchpad):
            failed.append(f"{target}: a folder on its path became a symlink")
            continue
        try:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:  # a file, a link, a socket, a FIFO: unlinked, never followed
                target.unlink()
        except FileNotFoundError:
            pass  # already gone counts as deleted
        except OSError as exc:
            failed.append(f"{target}: {exc.strerror or exc}")
            continue
        deleted.append(str(target))
    return deleted, failed
