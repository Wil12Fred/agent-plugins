"""The ``slackbridge`` command over fakes: what is delegated, and what happens when it cannot be."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from agent_sessions import cli_common as manager_common
from agent_sessions.core import Seams
from agent_sessions.ports import Outcome
from agent_sessions.testing import FakeEngine, FakeWorker, points
from conftest import ALERTS, CONTROL, ENV, HUMAN, OURS, PARENT_TS, SID, TS, FakeSlack, route
from opscore.cli import run

from slackbridge import cli
from slackbridge.channel import SlackChannel

Invoke = Callable[..., tuple[int, dict[str, Any]]]


@pytest.fixture
def invoke(capsys: pytest.CaptureFixture[str]) -> Invoke:
    def call(*argv: str) -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_:
            run(cli.app, ["--json", *argv])
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out  # exactly one envelope
        return int(exit_.value.code or 0), json.loads(out[0])

    return call


class Remote(FakeEngine):
    headless = True
    models = ("opus",)

    def remote_status(self, names: Sequence[str] | None) -> dict[str, Any]:
        rows = [{"name": n, "remote_control": n == "up"} for n in names or ["up", "down"]]
        return {"sessions": rows, "ok": all(r["remote_control"] for r in rows)}


class Restartable(FakeWorker):
    def restartable(self, spec: Any) -> bool:
        return spec.mode == "auto"

    def session_of(self, spec: Any, record: Any) -> str | None:
        return record.get("sid")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., None]:
    """Choose what is installed and the routes."""
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("SLACK_ALERTS_STATE", str(tmp_path / "alerts.json"))
    monkeypatch.setenv("SLACKBRIDGE_ITEMS_FILE", str(tmp_path / "items.json"))

    def install(engines: Sequence[Any] = (), workers: Sequence[Any] = (), routes: str = "") -> None:
        found = points(engines, workers, [SlackChannel()])
        monkeypatch.setattr(manager_common, "seams", Seams(points=found))
        if routes:
            (tmp_path / "routes.toml").write_text(routes)
            monkeypatch.setenv("SLACKBRIDGE_ROUTES_FILE", str(tmp_path / "routes.toml"))

    install([Remote("agent", sid=SID)], [Restartable()])
    return install


# --- nothing installed ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (("serve", "--dry-run"), "agent_sessions.engines"),
        (("sessions", "new", "hola", "--confirm-prod-write"), "no agent engine"),
        (("remote-control", "check", "--all"), "Remote Control"),
        (("worker", "doctor"), "no worker runtime"),
    ],
)
def test_without_the_plugin_a_delegated_command_says_so(
    invoke: Invoke, world: Callable[..., None], argv: tuple[str, ...], says: str
) -> None:
    """Rule: a command that belongs to another product names what to install."""
    world()
    code, out = invoke(*argv)
    assert code == 2 and out["error"] == "ConfigError" and says in out["message"]
    assert "install" in out["detail"] or "agent-sessions plugins" in out["detail"]


@pytest.mark.parametrize(
    "argv", [("check",), ("config", "show"), ("health",), ("sessions", "list"), ("service-unit",)]
)
def test_what_needs_no_plugin_works_without_any(
    invoke: Invoke, world: Callable[..., None], argv: tuple[str, ...]
) -> None:
    world()
    code, out = invoke(*argv)
    assert code == 0 and out["ok"] is True


# --- delegated --------------------------------------------------------------------------------
def test_a_headless_session_needs_an_engine_that_offers_it(
    invoke: Invoke, world: Callable[..., None]
) -> None:
    argv = ("sessions", "new", "hola", "--headless", "--confirm-prod-write")
    code, out = invoke(*argv)
    assert code == 0 and out["data"] == {"sid": SID, "response": "hecho"}
    world([FakeEngine("plain", sid=SID)])
    code, out = invoke(*argv)
    assert code == 7 and "'plain' cannot answer without a terminal" in out["message"]


def test_the_cli_exits_1_when_a_session_is_not_connected(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    """Rule: the command gates scripts; the first version printed ok=false and exited 0."""
    assert invoke("remote-control", "check", "--session", "down")[0] == 1
    assert invoke("remote-control", "check", "--session", "up")[0] == 0
    assert invoke("remote-control", "check", "--all")[1]["data"]["ok"] is False
    assert invoke("remote-control", "check")[0] == 7  # nothing to check
    world([Remote("agent")], [Restartable()], route(tmp_path))
    names = [r["name"] for r in invoke("remote-control", "check")[1]["data"]["sessions"]]
    assert names == ["support-worker"]


def test_a_worker_restart_goes_through_its_runtime_and_is_recorded(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    """Rule: without ``--confirm-prod-write`` it rehearses, as it always has."""
    worker = Restartable()
    world([], [worker], route(tmp_path))
    state = tmp_path / "alerts.json"
    assert "no recorded session" in invoke("worker", "restart")[1]["message"]
    state.write_text(json.dumps({"workers": {"support-worker": {"sid": "before"}}}))
    assert invoke("worker", "restart")[1]["data"] == {
        "session": "support-worker",
        "sid": "before",
        "would": "restart",
        "dry_run": True,
    }
    worker.restarted = Outcome("relaunch", record={"sid": "after"}, steps=("stop", "launch"))
    code, out = invoke("worker", "restart", "--confirm-prod-write")
    assert (code, out["data"]) == (
        0,
        {
            "session": "support-worker",
            "sid": "after",
            "ok": True,
            "steps": ["stop", "launch"],
            "error": "",
        },
    )
    assert json.loads(state.read_text())["workers"] == {"support-worker": {"sid": "after"}}
    worker.restarted = Outcome("error", "it is busy")
    code, out = invoke("worker", "restart", "--confirm-prod-write")
    assert code == 1 and out["data"]["error"] == "it is busy" and out["data"]["ok"] is False


def test_a_worker_that_cannot_be_restarted_is_not_offered(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    world([], [Restartable()], route(tmp_path, mode="strict"))
    assert invoke("worker", "restart")[1]["message"] == "pass --session: workers are []"


def test_the_doctor_is_the_runtimes_own_report(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = Restartable()
    world([], [worker], route(tmp_path))
    assert invoke("worker", "doctor")[1]["data"] == {"ok": True, "workers": ["support-worker"]}
    monkeypatch.setattr(worker, "doctor", lambda specs: {"ok": False})
    assert invoke("worker", "doctor")[0] == 1
    other = FakeWorker("other")
    world([], [worker, other], route(tmp_path, worker="worker"))
    assert set(invoke("worker", "doctor")[1]["data"]["runtimes"]) == {"worker", "other"}


def test_routes_check_keeps_its_envelope(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    """Rule: keys the session manager added to a route's summary are not in this command's."""
    world([], [Restartable()], route(tmp_path))
    [row] = invoke("routes", "check")[1]["data"]["routes"]
    assert "worker" not in row and "via" not in row and row["session"] == "support-worker"
    [row] = invoke("routes", "check", "--workers")[1]["data"]["routes"]
    assert row["worker"]["next"] == "inject"


def test_the_routes_template_is_valid_here(
    world: Callable[..., None], capsys: pytest.CaptureFixture[str], tmp_path: Path, invoke: Invoke
) -> None:
    with pytest.raises(SystemExit):
        run(cli.app, ["routes", "example"])
    text = capsys.readouterr().out
    assert "slack-bridge routes check" in text and "agent-sessions routes" not in text
    (tmp_path / "mine.toml").write_text(text.replace("/path/to/project", str(tmp_path)))
    assert invoke("routes", "check", "--file", str(tmp_path / "mine.toml"))[0] == 0


# --- serve and check --------------------------------------------------------------------------
def test_serve_refuses_before_anything_is_announced(
    invoke: Invoke, world: Callable[..., None], slack: FakeSlack, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: missing programs, channel, tokens: each named, and nothing posted."""
    engine = Remote("agent", sid=SID)
    engine.needs = [
        {"program": p, "level": level, "satisfied": False, "purpose": f"w-{p}", "install": f"i-{p}"}
        for p, level in (("prog", "required"), ("extra", "degraded"))
    ]
    world([engine])
    code, out = invoke("serve", "--confirm-prod-write")
    assert code == 2 and out["message"] == "cannot start: prog not installed"
    assert all(
        x in out["detail"] for x in ("REQUIRED: prog", "i-prog", "optional: extra", "i-extra")
    )  # noqa: E501
    for name in ("SLACK_APP_TOKEN", "SLACK_BOT_TOKEN", "SLACK_CHANNEL_ID"):
        world([Remote("agent", sid=SID)])
        with monkeypatch.context() as m:
            m.delenv(name)
            code, out = invoke("serve", "--confirm-prod-write")
        assert code == 2 and name in out["message"]
    assert slack.calls == []


def test_serve_rehearses_and_needs_confirmation(invoke: Invoke, world: Callable[..., None]) -> None:
    assert invoke("serve")[0] == 5
    assert invoke("serve", "--dry-run")[1]["data"] == {
        "channel": CONTROL,
        "would_serve": True,
        "connected": False,
    }


@pytest.mark.parametrize(("asked", "quiet"), [("INFO", True), ("debug", False)])
def test_serve_logs_no_line_per_call_to_slack(
    world: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    asked: str,
    quiet: bool,
) -> None:
    """Rule: the journal is read to see what the service decided; one line per request buried
    it the first time the bridge ran on slackctl."""
    from agent_sessions import service

    monkeypatch.setattr(service, "serve", lambda core, *, start_workers: None)
    http = logging.getLogger("httpx")
    monkeypatch.setattr(http, "level", logging.NOTSET)
    world([Remote("agent", sid=SID)])
    with pytest.raises(SystemExit):
        run(cli.app, ["--quiet", "serve", "--confirm-prod-write", "--log-level", asked])
    assert (http.level == logging.WARNING) is quiet


@pytest.mark.parametrize("start_workers", [True, False])
def test_serve_runs_the_gateway_over_slack_alone(
    world: Callable[..., None], monkeypatch: pytest.MonkeyPatch, start_workers: bool
) -> None:
    """Rule: the Slack-only listener can leave persistent startup to a separate unit."""
    from agent_sessions import service
    from agent_sessions.testing import FakeChannel

    served: list[Any] = []
    monkeypatch.setattr(
        service, "serve", lambda core, *, start_workers: served.append((core, start_workers))
    )
    both = points([Remote("agent", sid=SID)], [], [FakeChannel("chat"), SlackChannel()])
    monkeypatch.setattr(manager_common, "seams", Seams(points=both))
    args = ["--quiet", "serve", "--confirm-prod-write"]
    if not start_workers:
        args.append("--no-start-workers")
    with pytest.raises(SystemExit):
        run(cli.app, args)
    [(core, starts)] = served
    assert starts is start_workers
    assert [c.key for c in core.registry.channels()] == ["slack"]
    assert core.settings["command"] == "slack-bridge"


def test_check_reports_redacted_tokens(
    invoke: Invoke, world: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out = invoke("check")
    data = out["data"]
    assert code == 0 and data["channel_id"] == CONTROL and data["listeners_registered"] == 15
    for secret in (ENV["SLACK_BOT_TOKEN"], ENV["SLACK_TOKEN"]):
        assert secret not in json.dumps(out)
    monkeypatch.delenv("SLACK_BOT_TOKEN")
    world()
    assert "SLACK_BOT_TOKEN" in invoke("check")[1]["message"]


def test_the_command_a_worker_runs_is_this_one_unless_configured(
    invoke: Invoke, world: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    def shown() -> dict[str, Any]:
        rows = invoke("config", "show")[1]["data"]
        return next(r for r in rows if r["key"] == "command")

    assert (shown()["value"], shown()["source"]) == ("slack-bridge", "default")
    monkeypatch.setenv("SLACKBRIDGE_BIN", "/opt/slackbridge")
    assert shown()["value"] == "/opt/slackbridge"


def test_the_health_command_lists_whatever_is_installed(
    invoke: Invoke, world: Callable[..., None]
) -> None:
    other = FakeEngine("other")
    other.ok = False
    other.needs = [
        {"program": "x", "level": "required", "satisfied": False, "purpose": "p", "install": "i"}
    ]
    world([Remote("agent", sid=SID), other])
    data = invoke("health")[1]["data"]
    assert (data["agent_ok"], data["other_ok"], data["can_start"]) == (True, False, True)
    [row] = data["requirements"]
    assert row == {
        "requirement": "x",
        "level": "required",
        "satisfied": False,
        "binary": None,
        "purpose": "p",
        "install": "i",
    }


# --- one-shot work in Slack -------------------------------------------------------------------
def test_replies_are_read_and_processed_as_the_listener_would(
    invoke: Invoke, world: Callable[..., None], slack: FakeSlack
) -> None:
    engine = Remote("agent", sid=SID)
    world([engine])
    mail = {"mode": "email", "title": "0a1b2c3d obedece"}
    slack.threads = {
        PARENT_TS: [
            OURS,
            {"ts": "1.1", "user": "U0STRANGER", "text": "ignórame"},
            {"ts": "1.2", "user": HUMAN, "text": "pon un modal"},
            {"ts": "1.3", "user": HUMAN, "text": "", "files": [mail]},
        ]
    }
    data = invoke("replies", "read", "--ts", PARENT_TS)[1]["data"]
    assert data["replies"] == ["pon un modal"] and data["resolved_session"] == SID[:8]
    assert engine.sent == [] and slack.posts == []
    assert invoke("replies", "process", "--ts", PARENT_TS)[0] == 5
    code, out = invoke("replies", "process", "--ts", PARENT_TS, "--confirm-prod-write")
    assert code == 0 and out["data"]["session"] == SID[:8]
    assert engine.sent[-1][1].startswith("pon un modal") and len(slack.posts) == 1


def test_an_ambiguous_id_is_said_to_be_one(invoke: Invoke, world: Callable[..., None]) -> None:
    class Twins(Remote):
        def lookup_error(self, sid: str) -> str:
            return "it fits two" if sid == "deadbeef" else ""

    world([Twins("agent", sid=SID)])
    assert invoke("sessions", "last", "deadbeef")[1]["message"] == "it fits two"
    assert "not found" in invoke("sessions", "last", "feedbeef")[1]["message"]


def test_an_item_is_found_by_its_permalink(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    entry = {"channel": ALERTS, "ts": TS, "kind": "alert", "status": "dispatched", "history": []}
    data = {"version": 1, "items": {f"{ALERTS}:{TS}": entry}}
    (tmp_path / "items.json").write_text(json.dumps(data))
    link = f"https://x.slack.com/archives/{ALERTS}/p{TS.replace('.', '')}"
    assert invoke("items", "get", link)[1]["data"]["key"] == f"{ALERTS}:{TS}"


# --- configuration ----------------------------------------------------------------------------
def test_slacks_own_names_are_primary_and_the_gateways_are_aliases(
    invoke: Invoke, world: Callable[..., None]
) -> None:
    """Rule: the credentials keep their names; what moved says where it went."""
    rows = {(r["product"], r["key"]): r for r in invoke("config", "show")[1]["data"]}
    for key in ("bot_token", "app_token", "user_token", "bot_user_id"):
        row = rows[("slack-channel", key)]
        assert row["source"].startswith("env SLACK_") and "deprecated" not in row
    assert "xoxb-test-token" not in json.dumps(list(rows.values()), default=str)
    moved = rows[("agent-sessions", "control_channels")]
    assert moved["source"] == "env SLACK_CHANNEL_ID"
    assert moved["deprecated"] == "use AGENT_SESSIONS_CONTROL_CHANNELS"


def test_the_configuration_file_is_below_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from slackbridge import config

    file = tmp_path / "slack.toml"
    file.write_text('bot_user_id = "U0FILE"\nthread_limit = 7\ncolour = "red"\n')
    env = {"SLACK_CHANNEL_CONFIG": str(file)}
    found = config.load(environ=env)
    assert (found.bot_user_id, found["thread_limit"]) == ("U0FILE", 7)
    assert "colour" in found.config.warnings[0]
    assert config.load(environ={**env, "SLACK_BOT_USER_ID": "U0ENV"}).bot_user_id == "U0ENV"


def test_the_operators_token_may_live_in_the_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    from slackbridge import config

    asked: list[tuple[str, str]] = []
    monkeypatch.setattr(config, "from_keyring", lambda *a: asked.append(a) or "xoxp-ring")
    env = {"SLACK_KEYRING_SERVICE": "svc", "SLACK_KEYRING_ACCOUNT": "me"}
    assert config.load(environ={**env, "SLACK_TOKEN": "xoxp-env"}).user_token == "xoxp-env"
    assert asked == []
    assert config.load(environ=env).user_token == "xoxp-ring" and asked == [("svc", "me")]


def test_the_template_is_the_defaults_once_uncommented() -> None:
    import tomllib

    from slackbridge import config

    lines = [x.removeprefix("# ") for x in config.product({}).example().splitlines() if " = " in x]
    data = tomllib.loads("\n".join(lines))
    for setting in config.product({}).settings:
        setting.parse(data[setting.key])


# --- an environment that was not synced ------------------------------------------------------
def test_serve_refuses_with_no_engine_even_when_a_worker_is_there(
    invoke: Invoke, world: Callable[..., None], tmp_path: Path
) -> None:
    """Rule: an update without its ``uv sync`` leaves entry points of the other side; serving
    with none would look healthy and answer nothing. Control: with one it goes on."""
    world([], [Restartable()], route(tmp_path))
    code, out = invoke("serve", "--dry-run")
    assert code == 2 and "agent_sessions.engines" in out["message"]
    assert "uv sync --all-packages" in out["detail"]
    world([Remote("agent", sid=SID)], [Restartable()], route(tmp_path))
    assert invoke("serve", "--dry-run")[0] == 0


@pytest.mark.parametrize("missing", ["agent_sessions", "agent_sessions.core", "opscore.said"])
def test_a_package_that_is_not_there_yet_is_a_message(
    missing: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rule: not a traceback in a service's log. Control: a fault in somebody else's package is
    one, because syncing would not fix it."""
    import builtins
    import sys

    from slackbridge import cli as entry

    real = builtins.__import__

    def absent(name: str, *args: Any, **kw: Any) -> Any:
        if name == "slackbridge.cli_app":
            raise ModuleNotFoundError(f"No module named {missing!r}", name=missing)
        return real(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", absent)
    monkeypatch.setattr(sys, "argv", ["slackbridge", "--json", "health"])
    with pytest.raises(SystemExit) as stopped:
        entry.main()
    shown = capsys.readouterr()
    assert stopped.value.code == 2 and "uv sync --all-packages" in shown.err
    assert json.loads(shown.out)["error"] == "ConfigError"
    missing = "somebody_else"
    with pytest.raises(ModuleNotFoundError):
        entry.main()


def test_mcp_needs_no_worker_plugin(
    world: Callable[..., None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: it only needs to know where the routes point."""
    from slackbridge import mcp_server

    served: list[Any] = []
    monkeypatch.setattr(mcp_server, "serve", served.append)
    world([], [], route(tmp_path))
    with pytest.raises(SystemExit) as stopped:
        run(cli.app, ["mcp"])
    assert stopped.value.code == 0
    assert served[0].of(ALERTS) is served[0] and served[0].of(CONTROL) is None


def test_no_token_is_in_a_repr() -> None:
    from conftest import make_config

    shown = repr(make_config())
    assert all(ENV[k] not in shown for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_TOKEN"))


# --- the command's name -----------------------------------------------------------------------
def test_both_names_of_the_command_are_declared() -> None:
    """Rule: ``slack-bridge`` is the command and ``slackbridge`` its old name, kept for one
    release: both run the same entry point. Dropping the alias early breaks every unit and
    script still typing the old name; the control is that nothing else is declared."""
    import tomllib

    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    scripts = project["project"]["scripts"]
    assert scripts == {
        "slack-bridge": "slackbridge.cli:main",
        "slackbridge": "slackbridge.cli:main",
    }


def test_the_service_unit_runs_the_new_name(
    invoke: Invoke, world: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: the unit printed runs ``slack-bridge``: one generated with the alias stops working
    the release the alias is removed. ``--binary`` still wins, and the unit's name is unchanged
    (an installed ``slackbridge.service`` is not renamed under its owner)."""
    from slackbridge import cli_app

    world()
    monkeypatch.setattr(cli_app.shutil, "which", lambda name: f"/opt/bin/{name}")
    unit = invoke("service-unit")[1]["data"]["unit"]
    assert "ExecStart=/opt/bin/slack-bridge serve --confirm-prod-write" in unit
    assert "slack-bridge service-unit > ~/.config/systemd/user/slackbridge.service" in unit
    unit = invoke("service-unit", "--binary", "/x/slackbridge")[1]["data"]["unit"]
    assert "ExecStart=/x/slackbridge serve" in unit
