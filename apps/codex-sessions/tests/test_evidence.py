"""Which thread a client shows: its own log of the answers against the transcripts.

The failure: a client resumed with ``--last`` was alive and not found, because the app-server
had rewritten the shell snapshots its start was compared with.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from codex_sessions import config, evidence, processes
from codex_sessions.transcripts import CodexSession, parse_session

T = 1_796_325_000
PID = 4242


class World:
    def __init__(self, home: Path) -> None:
        self.home, self.cwd = home, str((home / "project").resolve())
        Path(self.cwd).mkdir(parents=True)
        self.db = sqlite3.connect(home / "logs_2.sqlite")
        self.db.execute(
            "CREATE TABLE logs (id INTEGER PRIMARY KEY, ts INTEGER, target TEXT,"
            " feedback_log_body TEXT, thread_id TEXT, process_uuid TEXT)"
        )

    def shows(self, *answers: tuple[int, str], pid: int = PID) -> None:
        for when, text in answers:
            size = len(text.encode())
            body = f"ConsolidateAgentMessage: transcript_cells.len()=9, source_len={size}"
            self.db.execute(
                "INSERT INTO logs (ts, target, feedback_log_body, process_uuid) VALUES (?,?,?,?)",
                (when, evidence.TARGET, body, f"pid:{pid}:uuid"),
            )
        self.db.commit()

    def thread(
        self,
        sid: str,
        *answers: tuple[int, str],
        start: int = T - 9000,
        parent: str | None = None,
        cwd: str | None = None,
    ) -> CodexSession:
        def line(when: int, kind: str, payload: dict[str, object]) -> str:
            stamp = datetime.fromtimestamp(when, UTC).isoformat().replace("+00:00", "Z")
            return json.dumps({"timestamp": stamp, "type": kind, "payload": payload})

        meta: dict[str, object] = {"id": sid, "cwd": cwd or self.cwd, "originator": "codex-tui"}
        meta["timestamp"] = datetime.fromtimestamp(start, UTC).isoformat()
        if parent:
            meta["parent_thread_id"] = parent
        lines = [line(start, "session_meta", meta)]
        lines += [line(w, "event_msg", {"type": "agent_message", "message": t}) for w, t in answers]
        path = self.home / f"{sid}.jsonl"
        path.write_text("\n".join(lines) + "\n")
        found = parse_session(path)
        assert found is not None
        return found

    def of(self, *sessions: CodexSession, pid: int = PID) -> tuple[str | None, bool]:
        return evidence.thread_of(pid, self.cwd, T - 5000, list(sessions))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setattr(config, "current", lambda: config.load(options={"home": str(tmp_path)}))
    return World(tmp_path)


ONE, TWO = (T, "Listo, tildes y eñes"), (T + 60, "otra respuesta")


def test_the_thread_is_the_one_whose_answers_were_shown(world: World) -> None:
    """Rule: time and exact bytes. The records of one answer may be a little apart."""
    world.shows(ONE, (TWO[0] + 2, TWO[1]))
    mine, other = world.thread("a", ONE, TWO), world.thread("b", (T, "x"), (T + 60, "y"))
    assert world.of(mine, other) == ("a", True)


def test_it_is_found_whatever_the_snapshots_say(world: World) -> None:
    """Rule: the case reported. No marker near the start, and still found; the pid is the one
    everything else (list, send, interrupt) uses."""
    world.shows(ONE, TWO)
    mine = world.thread("a", ONE, TWO)
    assert processes.match_clients([mine], [(PID, world.cwd, T - 4000.0)]) == {"a": PID}
    assert processes._match_by_start([mine], [(PID, world.cwd, T - 4000.0)]) == {}


@pytest.mark.parametrize(
    "answers",
    [
        (ONE,),  # one is a coincidence
        (ONE, (T + 64, "otra respuesta")),  # too far apart
        (ONE, (T + 60, "otra respuesta!")),  # another length
    ],
)
def test_less_than_that_proves_nothing(world: World, answers: tuple[tuple[int, str], ...]) -> None:
    world.shows(ONE, TWO)
    assert world.of(world.thread("a", *answers)) == (None, False)


def test_one_answer_shown_is_not_enough(world: World) -> None:
    world.shows(TWO)
    assert world.of(world.thread("a", ONE, TWO)) == (None, False)


def test_two_threads_with_the_same_answer_are_not_told_apart(world: World) -> None:
    world.shows(ONE, TWO)
    assert world.of(world.thread("a", ONE, TWO), world.thread("b", ONE, TWO)) == (None, False)


def test_a_subagent_is_never_the_client(world: World) -> None:
    """Rule: a copy of the conversation in a subagent does not hide it, nor is picked."""
    world.shows(ONE, TWO)
    sub = world.thread("sub", ONE, TWO, parent="a")
    assert world.of(world.thread("a", ONE, TWO), sub) == ("a", True)
    assert world.of(sub) == (None, False)


def test_the_newest_answer_decides(world: World) -> None:
    """Rule: after /resume in the client, the thread it left is not it."""
    world.shows(ONE, TWO, (T + 90, "ya en la otra"), (T + 99, "y otra más"))
    old = world.thread("a", ONE, TWO)
    new = world.thread("b", (T + 90, "ya en la otra"), (T + 99, "y otra más"))
    assert world.of(old, new) == ("b", True)


def test_a_thread_started_since_leaves_the_client_unknown(world: World) -> None:
    """Rule: after /new the old conversation must not be typed into: neither is claimed, by the
    start either. Control: one started before, or a subagent, changes nothing."""
    world.shows(ONE, TWO)
    mine = world.thread("a", ONE, TWO, start=T - 4000)
    newer = world.thread("b", start=T + 61)
    assert world.of(mine, newer) == (None, True)
    assert processes.match_clients([mine, newer], [(PID, world.cwd, T - 4000.0)]) == {}
    for harmless in (world.thread("c", start=T + 1), world.thread("d", start=T + 61, parent="a")):
        assert world.of(mine, harmless) == ("a", True)


def test_what_another_process_logged_is_not_evidence(world: World) -> None:
    """Rule: the pid exactly, and only since it started (a reused pid has an older past)."""
    world.shows(ONE, TWO, pid=PID * 10)
    world.shows(ONE, TWO, pid=99)
    mine = world.thread("a", ONE, TWO)
    assert world.of(mine) == (None, False)
    world.shows(ONE, TWO)
    assert evidence.thread_of(PID, world.cwd, T + 1000, [mine]) == (None, False)


def test_another_directory_is_not_searched(world: World) -> None:
    world.shows(ONE, TWO)
    assert world.of(world.thread("a", ONE, TWO, cwd="/usr")) == (None, False)


def test_two_clients_of_one_thread_are_left_out(world: World) -> None:
    world.shows(ONE, TWO)
    world.shows(ONE, TWO, pid=77)
    clients = [(PID, world.cwd, T - 4000.0), (77, world.cwd, T - 4000.0)]
    assert processes.match_clients([world.thread("a", ONE, TWO)], clients) == {}


def test_without_a_readable_log_the_start_still_decides(world: World) -> None:
    """Rule: the log is Codex's own and may change; losing it loses only what it adds."""
    (world.home / "logs_2.sqlite").write_bytes(b"not a database")
    mine = world.thread("a", ONE, TWO, start=T - 4000)
    assert processes.match_clients([mine], [(PID, world.cwd, T - 4001.0)]) == {"a": PID}


def test_a_recorded_process_identity_matches_without_conversation_evidence(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the session manager's recorded process identity is authoritative while it lives.
    Failure: a worker's own live thread was reported as not live because its answers had not yet
    produced enough evidence to distinguish it from the other workers in the folder."""
    mine = world.thread("a", start=T - 4000)
    monkeypatch.setattr(processes, "process_identity", lambda pid: "saved-process")
    assert processes.match_clients(
        [mine], [(PID, world.cwd, T - 4000.0)], records={"a": {"sid": "a", "proc": "saved-process"}}
    ) == {"a": PID}


def test_a_client_resume_argument_names_its_thread(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: Codex's own ``resume <sid>`` argument is a direct client/thread link, even before
    the client has shown two answers."""
    mine = world.thread("a", start=T - 4000)
    monkeypatch.setattr(processes, "_command_line", lambda pid: ["codex", "resume", "a"])
    assert processes.match_clients([mine], [(PID, world.cwd, T - 4000.0)]) == {"a": PID}
