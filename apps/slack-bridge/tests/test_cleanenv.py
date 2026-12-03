"""A worker must not inherit the Claude session that launched it.

Measured 2026-11-28: launched from a shell inside a Claude session — or into a tmux server
first started from one, which keeps the variables in its *global* environment — the worker
carried ``CLAUDECODE`` / ``CLAUDE_CODE_SESSION_ID`` / … and Claude Code treated it as a
child of that session: ``--name`` ignored, and ``/rename`` in either renamed both. Fixed by
hand with ``env -u`` and ``tmux set-environment -gu``; these tests pin the same fix. Nothing
here starts a process: the runners are replaced (and :mod:`conftest` refuses the real ones).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from claude_sessions import cleanenv
from terminals import tmux

from slackbridge import doctor
from slackbridge.routes import AlertRoute

LAUNCHER = {
    "CLAUDECODE": "1",
    "CLAUDE_CODE_SESSION_ID": "parent-sid",
    "CLAUDE_SOMETHING_NEW": "x",  # a session variable nobody has listed yet
    "CLAUDE_CONFIG_DIR": "/home/u/.claude-alt",  # user-level: must pass through
    "HOME": "/home/u",
}


def _unset(argv: list[str]) -> set[str]:
    """The names an ``env -u …`` prefix in ``argv`` removes."""
    i = argv.index("env")
    names, j = set(), i + 1
    while j < len(argv) and argv[j] == "-u":
        names.add(argv[j + 1])
        j += 2
    assert argv[j] == "claude", f"claude must follow the env prefix: {argv[i:]}"
    return names


@pytest.mark.parametrize("scoped", [False, True])
def test_the_worker_command_runs_without_session_vars(
    monkeypatch: pytest.MonkeyPatch, scoped: bool
) -> None:
    """Rule: the worker's command strips every session variable — the known list even when
    absent (the pane's env comes from tmux's global env, not from the launcher) and any
    other CLAUDE_* the launcher has — but keeps user-level config such as CLAUDE_CONFIG_DIR.
    Both the plain and the systemd-scope launch."""
    run = _Runner("")
    monkeypatch.setattr(tmux, "_tmux", run)
    monkeypatch.setattr(tmux, "_run", run)
    monkeypatch.setattr(tmux, "_under_systemd", lambda: scoped)
    for key, value in LAUNCHER.items():
        monkeypatch.setenv(key, value)
    cleanenv.worker_tmux().launch("w", "/srv", ["claude", "--x"])
    argv = list(run.calls[-1])
    gone = _unset(argv)
    assert set(cleanenv.SESSION_VARS) <= gone  # CLAUDE_JOB_DIR etc., absent from LAUNCHER
    assert {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SOMETHING_NEW"} <= gone
    assert "CLAUDE_CONFIG_DIR" not in gone and "HOME" not in gone  # the control
    assert argv[-2:] == ["claude", "--x"]
    assert argv[0] == ("systemd-run" if scoped else "new-session")


class _Runner:
    """A fake ``_tmux``/``_run`` that answers ``show-environment -g`` from a fixed text."""

    def __init__(self, global_env: str, *, rc: int = 0, stderr: str = "", unset_rc: int = 0):
        self.calls: list[tuple[str, ...]] = []
        self.global_env, self.rc, self.stderr, self.unset_rc = global_env, rc, stderr, unset_rc

    def __call__(self, *args: Any, env: Any = None) -> Any:
        argv = tuple(args[0]) if args and isinstance(args[0], list) else tuple(args)
        self.calls.append(argv)
        rc, out, err = 0, "", ""
        if "show-environment" in argv:
            rc, out, err = self.rc, self.global_env, self.stderr
        elif "set-environment" in argv:
            rc = self.unset_rc
        return type("R", (), {"returncode": rc, "stdout": out, "stderr": err})()


GLOBAL = "CLAUDECODE=1\nCLAUDE_CONFIG_DIR=/c\n-CLAUDE_PID\nPATH=/bin\nCLAUDE_EFFORT=high\n"


def test_launch_unsets_tmux_global_session_vars_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: before new-session, the session variables are removed from the tmux server's
    global environment (so later sessions in that server are clean too) through the
    replaceable runner; user config and already-removed (``-VAR``) entries are left alone."""
    run = _Runner(GLOBAL)
    monkeypatch.setattr(tmux, "_tmux", run)
    monkeypatch.setattr(tmux, "_run", run)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    cleanenv.worker_tmux().launch("w", "/tmp", ["claude"])
    unsets = [c for c in run.calls if c[0] == "set-environment"]
    assert unsets == [
        ("set-environment", "-gu", "CLAUDECODE"),
        ("set-environment", "-gu", "CLAUDE_EFFORT"),
    ]
    order = [c[0] for c in run.calls]
    assert order.index("set-environment") < order.index("new-session")


def test_the_scoped_launch_also_unsets_the_global_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: under systemd the launch goes through `_run` (systemd-run), and the global
    cleanup and the env prefix still apply."""
    run = _Runner(GLOBAL)
    monkeypatch.setattr(tmux, "_tmux", run)
    monkeypatch.setattr(tmux, "_run", run)
    monkeypatch.setattr(tmux, "_under_systemd", lambda: True)
    cleanenv.worker_tmux().launch("w", "/tmp", ["claude"])
    assert ("set-environment", "-gu", "CLAUDECODE") in run.calls
    [scoped] = [c for c in run.calls if c[0] == "systemd-run"]
    assert "CLAUDE_CODE_SESSION_ID" in _unset(list(scoped))


def test_global_cleanup_failures_are_returned_never_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: no tmux server is not an error (nothing to inherit); any other failure comes
    back as a message for the restart steps, and never blocks."""
    ops = cleanenv.worker_tmux()
    monkeypatch.setattr(tmux, "_tmux", _Runner("", rc=1, stderr="no server running on /s"))
    assert ops.scrub_global_env() == ([], "")
    monkeypatch.setattr(tmux, "_tmux", _Runner("", rc=1, stderr="permission denied"))
    assert ops.scrub_global_env() == ([], "show-environment -g: permission denied")
    monkeypatch.setattr(tmux, "_tmux", _Runner(GLOBAL, unset_rc=1))
    removed, err = ops.scrub_global_env()
    assert removed == [] and "CLAUDECODE" in err
    monkeypatch.setattr(tmux, "_tmux", _Runner(GLOBAL))
    assert ops.scrub_global_env() == (["CLAUDECODE", "CLAUDE_EFFORT"], "")


def test_tmux_itself_runs_without_session_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: the tmux client the bridge runs gets a clean environment, so a server it starts
    builds a clean global environment; user config still passes."""
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kw: Any) -> Any:
        seen.update(kw, argv=argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tmux.subprocess, "run", fake_run)
    monkeypatch.setattr(tmux, "_tmux", lambda *a, env=None: tmux._exec(["tmux", *a], env))
    for key, value in LAUNCHER.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    cleanenv.worker_tmux().launch("w", "/srv", ["claude"])
    env = seen["env"]
    assert "CLAUDECODE" not in env and "CLAUDE_SOMETHING_NEW" not in env
    assert env["CLAUDE_CONFIG_DIR"] == "/home/u/.claude-alt" and env["PATH"] == os.environ["PATH"]


def test_proc_environ_reads_nul_separated_pairs(tmp_path: Path) -> None:
    """Rule: the doctor reads a worker's environment from /proc/<pid>/environ, and says
    "unknown" (None) where it cannot rather than "clean"."""
    (tmp_path / "7").mkdir()
    (tmp_path / "7" / "environ").write_bytes(b"CLAUDECODE=1\0HOME=/h\0A=b=c\0")
    assert cleanenv.proc_environ(7, tmp_path) == {"CLAUDECODE": "1", "HOME": "/h", "A": "b=c"}
    assert cleanenv.proc_environ(8, tmp_path) is None


# --- doctor ---------------------------------------------------------------------------


def _route(session: str, terminal: str = "tmux") -> AlertRoute:
    return AlertRoute(
        name=session,
        channels=frozenset({"C1"}),
        trigger="*",
        session=session,
        cwd=Path("/srv"),
        instructions="x",
        permission_mode="dontAsk",
        terminal=terminal,
    )


class _Tmux:
    def __init__(self, panes: dict[str, int], global_env: dict[str, str] | None) -> None:
        self.panes, self.env = panes, global_env

    def exists(self, name: str) -> bool:
        return name in self.panes

    def pane_pid(self, name: str) -> int | None:
        return self.panes.get(name)

    def global_env(self) -> dict[str, str] | None:
        return self.env


def _diagnose(
    panes: dict[str, int],
    agents: list[dict[str, Any]],
    environs: dict[int, dict[str, str]],
    global_env: dict[str, str] | None = None,
    routes: list[AlertRoute] | None = None,
) -> dict[str, Any]:
    return doctor.diagnose(
        routes or [_route("a"), _route("b")],
        _Tmux(panes, {} if global_env is None else global_env),  # type: ignore[arg-type]
        agents,
        environ_of=environs.get,
    )


AGENTS = [
    {"sessionId": "s-a", "pid": 10, "name": "a"},
    {"sessionId": "s-b", "pid": 20, "name": "b"},
]


def test_doctor_passes_clean_workers() -> None:
    """Rule: the control — clean pane environments, unique names, clean tmux global env."""
    r = _diagnose({"a": 10, "b": 20}, AGENTS, {10: {"HOME": "/h"}, 20: {"CLAUDE_CONFIG_DIR": "/c"}})
    assert r["ok"] and [w["tainted"] for w in r["workers"]] == [False, False]
    assert r["workers"][0]["session_vars"] == 0 and r["tmux_global"]["session_vars"] == 0


def test_doctor_flags_a_worker_whose_environment_carries_session_vars() -> None:
    """Rule: session variables in the worker pane's /proc environ taint that worker only."""
    r = _diagnose({"a": 10, "b": 20}, AGENTS, {10: {"CLAUDECODE": "1"}, 20: {}})
    a, b = r["workers"]
    assert not r["ok"] and a["tainted"] and a["session_var_names"] == ["CLAUDECODE"]
    assert not b["tainted"]


def test_doctor_flags_a_name_carried_by_two_live_sessions() -> None:
    """Rule: the linkage shows in `claude agents --json` as one name on two live sessions."""
    agents = [*AGENTS, {"sessionId": "parent", "pid": 30, "name": "a"}]
    r = _diagnose({"a": 10, "b": 20}, agents, {10: {}, 20: {}})
    assert not r["ok"] and r["duplicate_names"] == {"a": ["s-a", "parent"]}
    assert r["workers"][0]["tainted"] and not r["workers"][1]["tainted"]


def test_doctor_flags_a_tainted_tmux_global_env_and_says_unknown_when_unreadable() -> None:
    """Rule: a tainted global env fails the check (the next launch inherits it); an
    unreadable /proc is "unknown", never counted as clean or as tainted; a background
    route is not a tmux worker and is not listed; two routes on one worker are one row."""
    r = _diagnose(
        {"a": 10},
        AGENTS,
        {},
        global_env={"CLAUDE_CODE_SESSION_ID": "p", "CLAUDE_CONFIG_DIR": "/c"},
        routes=[_route("a"), _route("a"), _route("bg", terminal="background")],
    )
    assert not r["ok"] and r["tmux_global"]["session_var_names"] == ["CLAUDE_CODE_SESSION_ID"]
    [a] = r["workers"]
    assert a["session_vars"] == "unknown" and not a["tainted"]


def test_a_variable_the_worker_is_given_is_not_stripped_from_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the backend's own CLAUDE_* variable (a context size) reaches the worker even when
    the launcher has it too; everything else with that prefix is still removed."""
    run = _Runner("")
    monkeypatch.setattr(tmux, "_tmux", run)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_MAX_CONTEXT_TOKENS", "1")
    ops = cleanenv.worker_tmux()
    ops.environment = lambda: {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "65536"}
    ops.launch("w", "/srv", ["claude"])
    argv = list(run.calls[-1])
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS=65536" in argv
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS" not in _unset(argv)
