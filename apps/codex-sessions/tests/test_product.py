"""Configuration, the engine contract and what is run — all offline."""

from __future__ import annotations

import json
import subprocess
import tomllib
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from opscore.errors import ConfigError, NotFoundError

from codex_sessions import config, drive, listing, processes, transcripts
from codex_sessions import sessions as codex
from codex_sessions.engine import ENGINE

ONE = "019ee964-1111-2222-3333-444455556666"
TWO = "019ee964-9999-2222-3333-444455556666"
REAL_EXECUTE = drive._execute


def transcript(home: Path, sid: str, cwd: str = "/tmp", answer: str = "done") -> None:
    folder = home / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    records = [
        {"type": "session_meta", "payload": {"id": sid, "cwd": cwd}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "ask"}},
        {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": answer}},
    ]
    (folder / f"rollout-{sid}.jsonl").write_text("\n".join(map(json.dumps, records)))


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    found = tmp_path / "codex"
    monkeypatch.setenv("CODEX_HOME", str(found))
    monkeypatch.setattr(processes, "codex_processes", list)
    monkeypatch.setattr(listing, "codex_processes", list)
    transcript(found, ONE)
    return found


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Commands that would have run, each answering nothing."""
    calls: list[list[str]] = []

    def execute(command: list[str], cwd: Path, timeout: float) -> tuple[int, str, str]:
        calls.append(command)
        return 0, "answer", ""

    monkeypatch.setattr(drive, "_execute", execute)
    return calls


def test_the_engine_is_found_by_entry_point() -> None:
    """Rule: one group, the session manager's; the previous one is gone with the code that
    read it."""
    assert [
        p.load() for p in entry_points(group="agent_sessions.engines") if p.name == "codex"
    ] == [ENGINE]
    assert not list(entry_points(group="slackbridge.engines"))


def test_an_ambiguous_id_is_explained_and_an_unknown_one_is_not(home: Path) -> None:
    """Rule (port, optional ``lookup_error``): only what a reader can act on. Control: one match,
    none, and no id at all say nothing."""
    transcript(home, TWO)
    why = ENGINE.lookup_error(ONE[:8])
    assert "ambiguous" in why and "fits 2 sessions" in why
    assert getattr(why, "code", "") == "codex.ambiguous"
    assert [ENGINE.lookup_error(s) for s in (ONE, "ffffffff", "", " ")] == ["", "", "", ""]


@pytest.mark.parametrize(
    ("row", "label"),
    [
        ({"status": "busy", "pid": None}, "working"),
        ({"status": "idle", "pid": 3}, "live"),
        ({"status": "idle", "pid": None}, "inactive"),
    ],
)
def test_the_status_label_tells_open_from_closed(row: dict[str, object], label: str) -> None:
    assert ENGINE.status_label(row) == label


def test_a_listing_never_shows_a_pid_that_live_pid_refuses(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: what a row offers to type into is what typing would use. By elimination the only
    session left was paired with the only client left, and that pid was then refused, or, worse,
    closed somebody else's client. Control: a pair the matcher accepts is listed."""
    clients: list[tuple[int, str, float]] = []
    monkeypatch.setattr(processes, "codex_processes", lambda: clients)
    monkeypatch.setattr(listing, "codex_processes", lambda: clients)
    session = codex.find_session(ONE)
    assert session.cwd
    clients[:] = [(77, str(Path(session.cwd).resolve()), 1.0)]
    monkeypatch.setattr(processes, "_rollouts", lambda pid: {ONE: 1.0})
    [row] = listing.list_sessions(all_projects=True, active_window=0)
    assert row["pid"] == processes.live_pid(session) == 77
    assert row["opening"] and row["opening"] == session.first_user
    assert row["status"] == "idle"
    clients.clear()
    [row] = listing.list_sessions(all_projects=True, active_window=0)
    assert row["status"] == "closed"


def test_unmatched_clients_do_not_make_every_old_thread_look_idle(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: an open client that cannot be placed leaves unrelated finished threads closed.
    Failure: one ambiguous worker changed the status of all roughly ninety-five other rows to
    idle, so the app displayed them as active."""
    clients = [(77, "/tmp", 1.0)]
    monkeypatch.setattr(processes, "codex_processes", lambda: clients)
    monkeypatch.setattr(listing, "codex_processes", lambda: clients)
    [row] = listing.list_sessions(all_projects=True, active_window=0)
    assert row["pid"] is None and row["status"] == "closed"


def test_a_working_exec_is_open_but_never_typed_into(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: ``codex exec`` owns an open rollout while it runs, but has no terminal. A send must
    refuse as busy instead of trying terminal injection or starting a conflicting resume."""
    clients = [(77, "/tmp", 1.0)]
    monkeypatch.setattr(processes, "codex_processes", lambda: clients)
    session = codex.find_session(ONE)
    monkeypatch.setattr(processes, "_rollouts", lambda pid: {ONE: 1.0})
    monkeypatch.setattr(processes, "_command_line", lambda pid: ["codex", "exec", "resume", ONE])
    assert processes.held_pid(session) == 77 and processes.live_pid(session) is None
    code, text = drive.dispatch(ONE, "wait")
    assert code == drive.UNFINISHED and "busy" in text.lower()


def test_the_engine_says_what_it_needs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the contract's keys; satisfied follows the machine. Control: both values."""
    from codex_sessions import engine

    assert ENGINE.key == "codex" and "Codex" in ENGINE.label
    for there in (True, False):
        monkeypatch.setattr(engine.shutil, "which", lambda n, there=there: n if there else None)
        needs = ENGINE.requirements()
        assert all(set(n) == {"program", "level", "satisfied", "purpose", "install"} for n in needs)
        assert [n["level"] for n in needs] == ["required", "degraded"]
        assert needs[0]["satisfied"] is there and ENGINE.healthy() is there


def test_a_row_carries_the_engine_key_whatever_the_binary_is(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the engine column was the binary's path, so a session manager did not know its
    engine."""
    monkeypatch.setenv("CODEX_BIN", "/opt/codex-1.2/bin/codex")
    rows = ENGINE.rows(project=None, all_projects=True, limit=5, include_closed=True)
    assert [r["engine"] for r in rows] == ["codex"]


class TestLookup:
    """Rule: an ambiguous prefix is not a missing session, and says so."""

    def test_ambiguous_and_missing_are_told_apart(self, home: Path) -> None:
        assert transcripts.find_session("019ee964").sid == ONE
        with pytest.raises(NotFoundError):
            transcripts.find_session("ffffffff")
        transcript(home, TWO)
        with pytest.raises(transcripts.AmbiguousSessionError) as raised:
            transcripts.find_session("019ee964")
        # the choices must differ from each other, or they are no help
        assert "019ee964-111" in str(raised.value.detail)
        assert "019ee964-999" in str(raised.value.detail)
        assert transcripts.find_session(TWO[:12]).sid == TWO

    def test_dispatch_and_archive_say_ambiguous(self, home: Path) -> None:
        transcript(home, TWO)
        assert drive.dispatch("019ee964", "x")[0] == 7
        assert "ambiguous" in ENGINE.dispatch("019ee964", "x", wait=1)
        assert "ambiguous" in ENGINE.archive("019ee964")
        assert drive.dispatch("ffffffff", "x")[0] == 2

    def test_one_session_in_two_files_is_not_ambiguous(self, home: Path) -> None:
        source = home / "sessions" / f"rollout-{ONE}.jsonl"
        (home / "sessions" / f"rollout-2-{ONE}.jsonl").write_text(source.read_text())
        assert transcripts.find_session("019ee964").sid == ONE


class TestCommand:
    """Rule: a prompt is data. `review` and `-c x=y` are a subcommand and an option of codex."""

    @pytest.mark.parametrize("prompt", ["review", "--yolo", "-csandbox_mode=x"])
    def test_a_prompt_is_never_read_as_an_option(
        self, home: Path, ran: list[list[str]], prompt: str
    ) -> None:
        drive.dispatch(ONE, prompt)
        drive.create_session(prompt, Path("/"))
        assert [c[c.index("--") + 1 :] for c in ran] == [[ONE, prompt], [prompt]]

    def test_binary_and_extra_arguments_are_configuration(
        self, home: Path, ran: list[list[str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rule: extras go to `exec`, before `resume`, which rejects most of them."""
        monkeypatch.setenv("CODEX_BIN", "/opt/codex")
        monkeypatch.setenv("CODEX_SESSIONS_EXEC_ARGS", "-s read-only -c 'a=\"b, c\"'")
        drive.dispatch(ONE, "hi")
        extras = ["-s", "read-only", "-c", 'a="b, c"']
        assert ran[0][:6] == ["/opt/codex", "exec", *extras]
        assert ran[0][6:8] == ["resume", "--all"]

    def test_codex_is_pointed_at_the_home_the_session_was_found_in(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rule: a home set in the file would be ours alone. Control: the default adds none."""
        monkeypatch.delenv("CODEX_HOME")
        seen: list[Any] = []

        def run(command: list[str], *, env: Any, **_: Any) -> Any:
            seen.append(env)
            return subprocess.CompletedProcess(command, 8, "", "boom")

        monkeypatch.setattr(drive.subprocess, "run", run)
        monkeypatch.setattr(drive.shutil, "which", lambda n: n)
        assert REAL_EXECUTE(["codex"], Path("/"), 1)[0] == 1  # its 8 is not our "unfinished"
        fixed = config.load(options={"home": str(home)})
        config.use(lambda: fixed)
        REAL_EXECUTE(["codex"], Path("/"), 1)
        assert "CODEX_HOME" not in seen[0] and seen[1]["CODEX_HOME"] == str(home)

    def test_a_failure_is_explained_and_an_answer_never_replaced(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rule: an answer about a codex login is an answer; a failure keeps its exit code."""
        said = "run the codex login command"
        monkeypatch.setattr(drive, "_execute", lambda *a: (0, said, ""))
        assert drive.dispatch(ONE, "x") == (0, said)
        monkeypatch.setattr(drive, "_execute", lambda *a: (1, "", said))
        code, text = drive.dispatch(ONE, "x")
        assert code == 1 and "not logged in" in text

    def test_a_failed_turn_says_why_and_not_its_warnings(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Rule: a failed turn is told by its error. With no credits left, the start-up warnings
        were passed on as the answer, and the session read as still at work."""
        why, warning = "Your workspace is out of credits.", "WARNING: asks a human for approval."
        started = {"type": "thread.started", "thread_id": ONE}
        progress = {"type": "item.completed", "item": {"type": "agent_message", "text": "I start"}}
        failed = {"type": "turn.failed", "error": {"message": why}}
        events = "\n".join(map(json.dumps, [started, progress, failed]))
        monkeypatch.setattr(drive, "_execute", lambda *a: (1, events, warning))
        assert drive.create_session("x", tmp_path) == (1, ONE, f"[error] {why}")
        printed = f"{warning}\nuser\nx\nERROR: {why}\nERROR: {why}"
        monkeypatch.setattr(drive, "_execute", lambda *a: (1, "", printed))
        assert drive.dispatch(ONE, "x") == (1, f"[error] {why}")
        # The control: a turn that ends well is told by its answer, whatever was printed.
        events = "\n".join(map(json.dumps, [started, progress, {"type": "turn.completed"}]))
        monkeypatch.setattr(drive, "_execute", lambda *a: (0, events, printed))
        assert drive.create_session("x", tmp_path) == (0, ONE, "I start")

    def test_no_answer_in_time_is_not_a_success(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(drive, "live_pid", lambda s: 7)
        monkeypatch.setattr(drive, "send_live", lambda pid, m: (True, "t"))
        monkeypatch.setattr(drive.time, "sleep", lambda s: None)
        code, text = drive.dispatch(ONE, "x", wait_timeout=0.001)
        assert code == drive.UNFINISHED and "still working" in text and "done" not in text


def test_an_old_unheld_thread_is_closed_regardless_of_age(home: Path) -> None:
    """Rule: age never makes a thread open; only a held rollout does."""
    found = codex.CodexSession(
        "a", Path("/x"), "/tmp", "2020-01-01T00:01:00+00:00", None, None, "", "", 0.0
    )
    assert processes.match_clients([found], [(1, "/tmp", 1.0)]) == {}


def test_the_old_constants_follow_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a name other code imports keeps working, and is no longer fixed at import."""
    monkeypatch.setenv("CODEX_HOME", "/srv/codex")
    monkeypatch.setenv("CODEX_BIN", "codex-x")
    assert Path("/srv/codex") == codex.CODEX_HOME and codex.CODEX_BIN == "codex-x"
    assert Path("/srv/codex/sessions") == codex.SESSIONS_DIR
    assert (codex.RESUME_TIMEOUT, codex.START_WINDOW) == (900, 120)
    with pytest.raises(AttributeError):
        _ = codex.NOPE


@pytest.mark.parametrize(
    ("variable", "bad"),
    [
        ("CODEX_HOME", "relative"),
        ("CODEX_SESSIONS_TIMEOUT", "0"),
        ("CODEX_SESSIONS_WAIT", "soon"),
        ("CODEX_SESSIONS_POLL", "-1"),
        ("CODEX_SESSIONS_START_WINDOW", "inf"),
        ("CODEX_SESSIONS_EXEC_ARGS", "-m x -- y"),
        ("CODEX_SESSIONS_EXEC_ARGS", "'unclosed"),
    ],
)
def test_a_bad_value_names_its_variable(
    monkeypatch: pytest.MonkeyPatch, variable: str, bad: str
) -> None:
    config.load()
    monkeypatch.setenv(variable, bad)
    with pytest.raises(ConfigError, match=variable):
        config.load()


def test_the_example_is_valid_once_uncommented() -> None:
    body = "\n".join(line[2:] for line in config.PRODUCT.example().splitlines() if " = " in line)
    data = tomllib.loads(body)
    assert set(data) == {s.key for s in config.PRODUCT.settings}
    for setting in config.PRODUCT.settings:
        setting.parse(data[setting.key])


def test_no_source_names_a_channel_or_another_agent() -> None:
    """Rule: the layer table. Control: the scan does find what the package is about."""
    sources = {f: f.read_text().lower() for f in Path(config.__file__).parent.rglob("*.py")}
    # CLOCK_TOLERANCE is a tolerance, not a service
    bodies = [text.replace("clock_slack", "") for text in sources.values()]
    assert any("codex" in b for b in bodies)
    assert not [b for b in bodies if "slack" in b or "claude" in b or "import agent_sessions" in b]


def test_a_host_listed_as_available_satisfies_the_degraded_requirement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from codex_sessions import engine

    for rows, want in (
        ([{"enabled": True, "available": True}], True),
        ([{"enabled": False, "available": True}], False),
    ):
        monkeypatch.setattr(engine, "hosts", SimpleNamespace(known=lambda rows=rows: rows))
        assert ENGINE.requirements()[1]["satisfied"] is want
