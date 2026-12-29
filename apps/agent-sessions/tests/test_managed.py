"""What a client starts from a profile: which ones it may, under which name, and how it ends."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import World, route_toml
from opscore.errors import ValidationError
from test_cli import MANUAL, Invoke, invoke, stack  # noqa: F401 - fixtures

from agent_sessions import starting
from agent_sessions.ports import Outcome, Record
from agent_sessions.scope import Scope
from agent_sessions.sessions import Sessions
from agent_sessions.testing import FakeEngine, FakeSpec, FakeWorker


class Runs(FakeWorker):
    """Launches once, then runs until its session is closed."""

    def __init__(self) -> None:
        super().__init__("worker")
        self.up: dict[str, str] = {}
        self.ever: list[str] = []

    def deliver(self, spec: FakeSpec, record: Record, prompt: str, *, recent: bool) -> Outcome:
        self.prompts.append((spec.session, prompt))
        resumed = str(record.get("sid") or "")
        self.up[spec.session] = resumed or f"0000{len(self.prompts)}-{spec.session}"
        self.ever.append(self.up[spec.session])
        return Outcome("launch", record={"sid": self.up[spec.session]}, launched=True)

    def inspect(self, spec: FakeSpec, record: Record) -> Outcome:
        return Outcome("idle" if spec.session in self.up else "launch")

    def session_of(self, spec: FakeSpec, record: Record) -> str | None:
        return str(record.get("sid") or "") or None


class Agent(FakeEngine):
    """The sessions ``runs`` has up."""

    def __init__(self, runs: Runs, folder: Path) -> None:
        super().__init__("agent", rows=[])
        self.runs, self.at = runs, folder

    def resolve(self, sid: str) -> str | None:
        return sid if sid in self.runs.ever else None

    def folder(self, sid: str) -> str:
        return str(self.at)

    def live_pid(self, sid: str) -> int | None:
        return 7 if sid in self.runs.up.values() else None

    def archive(self, sid: str) -> str:
        self.runs.ever.remove(sid)
        self.archived_sids.append(sid)
        return "archivada"

    def archived(self, limit: int) -> list[dict[str, Any]]:
        return [{**r, "project": str(self.at)} for r in super().archived(limit)]


@pytest.fixture
def running(tmp_path: Path, project: Path) -> World:
    text = route_toml(project) + MANUAL.format(project=project)
    runs = Runs()
    made = World(tmp_path, text, engines=[Agent(runs, project)], worker=runs)
    made.restart()
    return made


def seen(running: World, folder: Path) -> Sessions:
    return running.core.sessions.seen_by(Scope((folder.resolve(),)))


def ended(running: World, name: str) -> None:
    """Its process is gone, and the seconds a launch is taken for running have passed."""
    del running.worker.up[name]  # type: ignore[attr-defined]
    running.clock.now += 60


def test_only_profiles_of_several_that_no_route_uses_are_offered(
    running: World, project: Path, tmp_path: Path
) -> None:
    """Rule: a route's worker is one; a second of its name would break what the route does."""
    [one] = seen(running, project).startable()
    assert (one["profile"], one["running"], one["instances"]) == ("tech", 0, 2)
    with pytest.raises(ValidationError, match="'support-worker' is not a profile that can be"):
        seen(running, project).start_worker("support-worker", "hola")
    elsewhere = seen(running, tmp_path / "elsewhere")
    assert elsewhere.startable() == []
    with pytest.raises(ValidationError):
        elsewhere.start_worker("tech", "hola")
    assert running.worker.prompts == []


def test_each_is_started_under_a_name_of_its_own_and_its_place_is_freed(
    running: World, project: Path
) -> None:
    """Rule: closed, it leaves its place; archived, its name too, and nothing resumes it."""
    client = seen(running, project)
    first, second = (client.start_worker("tech", f"ticket {n}") for n in (1, 2))
    assert first.ok and first.sid and first.name != second.name
    assert first.name.startswith("tech-") and running.worker.prompts[0] == (first.name, "ticket 1")
    with pytest.raises(ValidationError, match="already has 2 session"):
        client.start_worker("tech", "ticket 3")
    ended(running, first.name)
    assert client.startable()[0]["running"] == 1
    assert client.start_worker("tech", "ticket 3").ok  # closing it was enough

    store = running.core.store
    assert store.worker_record(first.name)["sid"] == first.sid  # control: not forgotten yet
    assert client.archive(first.sid) == "archivada"
    assert first.name not in store.instances() and store.worker_record(first.name) == {}
    ended(running, second.name)
    # The operator may give the name again: it is an empty session.
    routes = running.core.routes
    name, worker = starting.of_profile(routes, starting.known(routes, store), "tech", first.name)
    starting.launch(routes, store, name, worker, 20.0, profile="tech", prompt="otro")
    assert store.worker_record(name)["sid"] != first.sid

    # Archived, it is still known for what it was: never deleted from here, nor does archiving it
    # once more take the name from the session that has it now.
    assert "es la sesión del worker" in client.delete(first.sid)
    assert [r["can"] for r in client.archived()] == [["close", "archive"]]
    running.worker.ever.append(first.sid)  # type: ignore[attr-defined]
    client.archive(first.sid)
    assert name in store.instances()


def test_no_other_session_takes_a_workers_name(running: World, project: Path) -> None:
    client = seen(running, project)
    started = client.start_worker("tech", "x")
    running.worker.ever.append("ffff9999-hand")  # type: ignore[attr-defined]
    for name in ("support-worker", "Support-Worker", "tech", started.name, "TECH-mine"):
        assert not client.rename("ffff9999-hand", name)[0], name
    assert client.rename("ffff9999-hand", "pagos")[0]  # control


def test_the_command_names_it_too_and_acts_for_a_client(
    stack: World,  # noqa: F811
    invoke: Invoke,  # noqa: F811
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: `--as` is the same view a channel has. Control: without it, the operator's."""
    (stack.tmp / "routes.toml").write_text(route_toml(project) + MANUAL.format(project=project))
    _, env = invoke("--json", "workers", "start", "--profile", "tech", "--confirm-prod-write")
    [row] = env["data"]["workers"]
    assert row["worker"].startswith("tech-") and len(row["worker"]) == len("tech-") + 4

    (tmp_path / "shop/workers").mkdir(parents=True)
    (tmp_path / "shop/workers/routes.toml").write_text("")
    (tmp_path / "index.toml").write_text(f"[shop]\npath = '{tmp_path / 'shop'}'\n")
    monkeypatch.setenv("AGENT_SESSIONS_PROJECTS_FILE", str(tmp_path / "index.toml"))
    monkeypatch.setenv("AGENT_SESSIONS_PROJECTS", "phone=shop")
    assert invoke("--json", "sessions", "last", "0a1b2c3d")[0] == 0
    assert invoke("--json", "sessions", "--as", "phone", "last", "0a1b2c3d")[0] == 4
    assert invoke("--json", "sessions", "--as", "phone", "list")[1]["data"] == []
    code, env = invoke("--json", "sessions", "--as", "fone", "list")
    assert code != 0 and "no project is given to client 'fone'" in env["message"]
