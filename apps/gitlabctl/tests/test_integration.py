"""Against a real GitLab: opt-in (`-m integration`), reads only, skipped when unconfigured.

Set GITLAB_HOST and GITLAB_TOKEN (a read_api token is enough). Nothing here writes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, timedelta

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (os.environ.get("GITLAB_HOST") and os.environ.get("GITLAB_TOKEN")),
        reason="needs GITLAB_HOST and GITLAB_TOKEN of a real GitLab",
    ),
]


def run(*args: str) -> dict[str, object]:
    done = subprocess.run(
        [sys.executable, "-m", "gitlabctl", "--json", *args],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    envelope: dict[str, object] = json.loads(done.stdout)
    assert envelope["ok"], envelope
    assert os.environ["GITLAB_TOKEN"] not in done.stdout + done.stderr
    return envelope


def test_the_token_reads_its_own_user_by_path_and_by_operation() -> None:
    by_path = run("api", "request", "GET", "/user")["data"]
    by_name = run("get-api-v4-user")["data"]
    assert isinstance(by_path, dict) and isinstance(by_name, dict)
    assert by_path["id"] == by_name["id"]


def test_reviews_of_the_last_month_answer() -> None:
    since = (date.today() - timedelta(days=30)).isoformat()
    data = run("reviews", "--since", since)["data"]
    assert isinstance(data, dict) and data["count"] == len(data["merge_requests"])  # type: ignore[arg-type]
