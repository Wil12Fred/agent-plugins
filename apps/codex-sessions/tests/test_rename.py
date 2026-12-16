"""A session is named by Codex itself, over its app server."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from codex_sessions import config, saved

SID = "aaaaaaaa-0000-4000-8000-000000000001"
SERVER = """#!{python}
import json, sys
for line in sys.stdin:
    asked = json.loads(line)
    open({log!r}, "a").write(line)
    if "id" not in asked:
        continue
    print("not json")
    print(json.dumps({{"method": "some/notification"}}))
    refused = asked["method"] == "thread/name/set" and asked["params"]["name"] == "no"
    said = {{"error": {{"message": "thread not found"}}}} if refused else {{"result": {{}}}}
    print(json.dumps({{"id": asked["id"], **said}}), flush=True)
"""


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path, program = tmp_path / "log", tmp_path / "codex"
    program.write_text(SERVER.format(python=sys.executable, log=str(path)))
    program.chmod(0o755)
    Path.home().mkdir(exist_ok=True)
    now = config.current()
    monkeypatch.setattr(
        config, "current", lambda: type(now)(**{**now.__dict__, "binary": str(program)})
    )
    return path


def test_it_is_asked_after_the_greeting_and_a_refusal_says_why(log: Path) -> None:
    done, words = saved.rename_session(SID, "Pagos ñ")
    assert done is True, words
    assert "Pagos ñ" in words
    assert [
        line.split('"method": "')[1].split('"')[0] for line in log.read_text().splitlines()
    ] == [
        "initialize",
        "initialized",
        "thread/name/set",
    ]
    done, words = saved.rename_session(SID, "no")
    assert done is False and "thread not found" in words


def test_a_piece_of_an_id_is_never_sent(log: Path) -> None:
    assert saved.rename_session(SID[:8], "x")[0] is False
    assert not log.exists()
