"""Search and assign: the arguments, before any network call."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest


def _run(*args: str) -> tuple[int, dict[str, object]]:
    done = subprocess.run(
        [sys.executable, "-m", "jiractl", "--json", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


@pytest.mark.parametrize(
    "args", [(), ("project = X", "--profile", "mine"), ("project = X", "--pending")]
)
def test_search_takes_jql_or_a_profile(args: tuple[str, ...]) -> None:
    """Rule: exactly one of the two, and --pending belongs to a profile."""
    code, envelope = _run("search", *args)
    assert code != 0 and envelope["error"] == "ValidationError"


def test_a_rehearsed_assignment_applies_nothing() -> None:
    code, envelope = _run("assign", "PROJ-1", "--assignee", "someone", "--dry-run")
    assert code == 0
    assert envelope["data"] == {"issue": "PROJ-1", "assignee": "someone", "applied": False}


def test_assign_requires_an_assignee() -> None:
    """Rule: there is no "unassign by omission"."""
    code, _ = _run("assign", "PROJ-1", "--dry-run")
    assert code != 0
