"""``hosted``: the books server a shared host (``mcp-hub``) mounts, once per library and
audience, read-only."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import FIXTURES
from opscore.errors import ConfigError, NotFoundError, ValidationError

from bookkit import mcp_server


def library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    shutil.copytree(FIXTURES / "good", root / "maths" / "good")
    shutil.copytree(FIXTURES / "support", root / "support")
    return root


def call(root: Path, name: str, *, writes: bool, **arguments: Any) -> tuple[Any, bool]:
    payload, is_error = mcp_server.call(name, arguments, root, library=True, writes=writes)
    return json.loads(payload), is_error


def test_a_hosted_server_without_its_library_is_refused_naming_the_mount() -> None:
    """Rule: no default library. A guessed directory would answer "no such book" for books
    that exist; the error says the mount that fixes it."""
    with pytest.raises(ConfigError) as refused:
        mcp_server.hosted()
    assert 'server = "books"' in refused.value.detail and "library" in refused.value.detail


def test_a_library_that_is_not_a_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError, match="not a directory"):
        mcp_server.hosted(library=str(tmp_path / "missing"))


def test_referrals_need_an_audience(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="audience"):
        mcp_server.hosted(library=str(library(tmp_path)), referrals=True)


def test_a_hosted_server_refuses_the_writes_and_still_reads(tmp_path: Path) -> None:
    """Rule: a shared host serves reading only; a write stays with `bookkit mcp`. Control: the
    same write, on a server that allows writes, reaches the book (which refuses it for its own
    reason); and the hosted one still searches."""
    root = library(tmp_path)
    add = {"book": "arithmetic", "title": "X", "parent": "01-numbers.md#1.1", "hints": {"es": "x"}}
    refused, is_error = call(root, "book_section_add", writes=False, **add)
    assert is_error and "writes stay with" in json.dumps(refused)
    reached, _ = call(root, "book_section_add", writes=True, **add)
    assert "writes stay with" not in json.dumps(reached) and "translations" in json.dumps(reached)
    found, is_error = call(root, "book_search", writes=False, query="fraction")
    assert not is_error and found["data"]["hits"]


def test_a_hosted_server_is_built(tmp_path: Path) -> None:
    assert mcp_server.hosted(library=str(library(tmp_path)), audience="client") is not None
