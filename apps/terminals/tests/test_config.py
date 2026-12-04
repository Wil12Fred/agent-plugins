"""What can be configured, and that it is read when used — no real terminal is touched."""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from opscore.errors import ConfigError

import terminals
from terminals import config, hosts, konsole, submit, tmux, vscode


class Extra:
    name = "extra"

    def find(self, pid: int, family: set[int]) -> str | None:
        return "t"

    def describe(self, target: str) -> str:
        return "extra:t"

    def send(self, target: str, message: str, unsent: Any) -> tuple[bool, str]:
        return True, "extra"

    def interrupt(self, target: str) -> str:
        return "extra ESC"


def plug(monkeypatch: pytest.MonkeyPatch, **points: Any) -> None:
    """Pretend packages offering these hosts are installed."""

    def point(name: str, host: Any) -> Any:
        def load() -> Any:
            if isinstance(host, Exception):
                raise host
            return host

        return SimpleNamespace(name=name, value=f"pkg:{name}", load=load)

    found = [point(n, h) for n, h in points.items()]
    monkeypatch.setattr(
        config, "entry_points", lambda group: found if group == "terminals.hosts" else []
    )


def toml(tmp_path: Path, body: str) -> None:
    target = tmp_path / "xdg" / "terminals" / "config.toml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body)


def test_hosts_are_the_enabled_ones_in_their_order(tmp_path: Path) -> None:
    """Rule: configuration decides which hosts are tried. Control: the default is all three."""
    assert [h.name for h in terminals.enabled()] == ["tmux", "konsole", "vscode"]
    toml(tmp_path, 'hosts = ["vscode", "tmux"]')
    assert [h.name for h in terminals.enabled()] == ["vscode", "tmux"]


@pytest.mark.parametrize("variable", ["TERMINALS_HOSTS", "TERMINALS_OPEN_IN"])
def test_an_unknown_host_is_refused_and_named(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    """Rule: a typo must not silently drop a host. Control: a known one is accepted."""
    monkeypatch.setenv(variable, "konsol")
    with pytest.raises(ConfigError, match=f"{variable}.*konsol.*known: konsole"):
        config.load()
    monkeypatch.setenv(variable, "konsole")
    config.load()


def test_a_package_can_add_a_host_but_not_replace_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: third-party hosts come from the entry point group and are used once enabled."""
    plug(monkeypatch, extra=Extra(), tmux=Extra(), konsole=Extra())
    assert "extra" not in [h.name for h in terminals.enabled()]
    monkeypatch.setenv("TERMINALS_HOSTS", "extra,tmux")
    assert terminals.send(1, "x") == (True, "extra")
    assert isinstance(terminals.enabled()[1], tmux.TmuxPane)
    rows = hosts.known()
    assert len(rows) == 4  # the taken name is not listed twice
    row = next(r for r in rows if r["name"] == "extra")
    assert row["enabled"] and row["source"] == "plugin" and row["available"] is None


def test_a_broken_host_is_an_error_only_where_it_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plug(monkeypatch, bad=RuntimeError("boom"), half=SimpleNamespace(find=lambda *a: None))
    assert len(terminals.enabled()) == 3
    problems = {r["name"]: r["problem"] for r in hosts.known()}
    assert "boom" in problems["bad"] and "describe, send, interrupt" in problems["half"]
    monkeypatch.setenv("TERMINALS_HOSTS", "bad")
    with pytest.raises(ConfigError, match="boom"):
        terminals.locate(1)


def test_settings_are_read_when_used_not_at_import(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: a default bound at import made the code look configurable while being fixed."""
    before = submit.submit_settle("x" * 100_000)
    monkeypatch.setenv("TERMINALS_SETTLE_MAX", "1.5")
    assert (before, submit.submit_settle("x" * 100_000)) == (3.0, 1.5)
    monkeypatch.setenv("TERMINALS_PANE_WIDTH", "99")
    monkeypatch.setenv("TERMINALS_PANE_HEIGHT", "9")
    argv = tmux.launch_argv("n", "/", ["p"], scoped=False)
    assert argv[argv.index("-x") :][:4] == ["-x", "99", "-y", "9"]
    seen: list[float] = []
    monkeypatch.setattr(tmux.subprocess, "run", lambda *a, timeout, **k: seen.append(timeout))
    monkeypatch.setenv("TERMINALS_TMUX_TIMEOUT", "2")
    tmux._exec(["tmux"], None)
    assert seen == [2.0]


def test_one_object_can_stand_in_for_the_whole_configuration() -> None:
    fixed = config.load(options={"retries": 0, "settle_base": 0.1})
    config.use(lambda: fixed)
    assert submit.submit_settle("") == 0.1


@pytest.mark.parametrize(
    ("variable", "bad"),
    [
        ("TERMINALS_SETTLE_BASE", "-1"),
        ("TERMINALS_SETTLE_MAX", "nan"),
        ("TERMINALS_RETRIES", "1.5"),
        ("TERMINALS_TMUX_TIMEOUT", "0"),
        ("TERMINALS_PANE_WIDTH", "0"),
        ("TERMINALS_VSCODE_PROCESS", "("),
        ("TERMINALS_VSCODE_INBOX", "relative.jsonl"),
        ("CLAUDE_HOME", "relative"),
    ],
)
def test_a_bad_value_names_its_variable(
    monkeypatch: pytest.MonkeyPatch, variable: str, bad: str
) -> None:
    monkeypatch.setenv(variable, bad)
    with pytest.raises(ConfigError, match=variable):
        config.load()


def test_the_inbox_keeps_its_place_and_can_be_moved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: the published extension reads the old path, so it is the default; an explicit
    setting beats the old variable, which is reported as deprecated."""
    assert tmp_path / "home" / ".claude" / "vscode-inbox.jsonl" == vscode.INBOX
    monkeypatch.setenv("CLAUDE_HOME", str(tmp_path / "old"))
    assert tmp_path / "old" / "vscode-inbox.jsonl" == vscode.INBOX
    row = next(r for r in config.resolve().show() if r["key"] == "vscode_inbox")
    assert row["source"] == "env CLAUDE_HOME" and "TERMINALS_VSCODE_INBOX" in row["deprecated"]
    toml(tmp_path, f'vscode_inbox = "{tmp_path}/mine.jsonl"')
    assert tmp_path / "mine.jsonl" == vscode.INBOX


def test_a_configured_qdbus_that_is_missing_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: refuse rather than fall back to another program. Control: unset finds one."""
    monkeypatch.setattr(konsole.shutil, "which", lambda n: f"/bin/{n}" if n == "qdbus" else None)
    assert konsole.qdbus() == "/bin/qdbus"
    monkeypatch.setenv("TERMINALS_QDBUS", "qdbus-nope")
    with pytest.raises(ConfigError, match="qdbus-nope"):
        konsole.qdbus()


def test_retries_and_recheck_drive_the_second_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERMINALS_RETRIES", "2")
    monkeypatch.setenv("TERMINALS_RECHECK", "0.25")
    slept: list[float] = []
    monkeypatch.setattr(konsole.time, "sleep", slept.append)
    monkeypatch.setattr(
        konsole.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 0, "", "")
    )
    ok, _ = konsole.Konsole().send(("q", "s", "/p"), "x", lambda *a: True)
    assert not ok and slept[1:] == [0.25, 0.25]


class TestOpen:
    """Rule: `open` opens where it was told, or says it cannot."""

    @pytest.fixture(autouse=True)
    def _record(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened: list[Any] = []
        monkeypatch.setattr(konsole.subprocess, "Popen", lambda c, **k: self.opened.append(c))
        monkeypatch.setattr(vscode, "write", self.opened.append)
        monkeypatch.setattr(vscode, "running", lambda: True)

    def test_auto_prefers_a_running_vs_code_then_a_window(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert terminals.open_terminal("ls", Path("/"), name="n")[0]
        monkeypatch.setattr(vscode, "running", lambda: False)
        monkeypatch.setenv("TERMINALS_KONSOLE", "/opt/konsole")
        assert terminals.open_terminal("ls", Path("/"), name="n") == (True, "Konsole")
        assert self.opened[0]["new_terminal"] and self.opened[1][0] == "/opt/konsole"

    def test_the_preference_is_configuration_and_the_caller_beats_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TERMINALS_OPEN_IN", "konsole")
        assert terminals.open_terminal("ls", Path("/"), name="n")[1] == "Konsole"
        assert "VS Code" in terminals.open_terminal("ls", Path("/"), name="n", terminal="vscode")[1]

    def test_tmux_opens_a_named_detached_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        launched: list[tuple[str, str, list[str]]] = []
        monkeypatch.setattr(
            tmux.Tmux,
            "launch",
            lambda _self, name, cwd, argv: (launched.append((name, cwd, argv)), (True, ""))[1],
        )
        ok, info = terminals.open_terminal("claude --name n", Path("/"), name="n", terminal="tmux")
        assert ok and info == "tmux:n"
        assert launched == [("n", "/", ["claude", "--name", "n"])]

    @pytest.mark.parametrize("wanted", ["nope"])
    def test_a_host_that_cannot_open_is_refused_not_swapped_for_konsole(self, wanted: str) -> None:
        ok, info = terminals.open_terminal("ls", Path("/"), name="n", terminal=wanted)
        assert not ok and wanted in info and not self.opened


def test_tmux_and_interrupt_failures_are_reported_not_claimed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the exit code was ignored and success reported. Control: exit 0 succeeds."""
    monkeypatch.setattr(tmux.time, "sleep", lambda s: None)
    code = 1

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, code, "", "can't find pane")

    monkeypatch.setattr(tmux.subprocess, "run", run)
    ok, info = tmux.TmuxPane().send("s:0.0", "x", None)
    assert not ok and "can't find pane" in info
    with pytest.raises(OSError, match="can't find pane"):
        tmux.TmuxPane().interrupt("s:0.0")
    with pytest.raises(OSError, match="refused the key"):
        konsole.Konsole().interrupt(("q", "s", "/p"))
    code = 0
    assert tmux.TmuxPane().send("s:0.0", "x", None) == (True, "tmux:s:0.0")


def test_the_example_is_valid_once_uncommented() -> None:
    body = "\n".join(line[2:] for line in config.PRODUCT.example().splitlines() if " = " in line)
    data = tomllib.loads(body)
    assert set(data) == {s.key for s in config.PRODUCT.settings}
    for setting in config.PRODUCT.settings:
        setting.parse(data[setting.key])


def test_no_source_names_an_agent_outside_the_compatibility_constants() -> None:
    """Rule: this package knows terminals only. Control: the old names are found in `legacy`."""
    named = {
        f.name
        for f in Path(config.__file__).parent.rglob("*.py")
        if any(word in f.read_text().lower() for word in ("claude", "codex", "slack"))
    }
    assert named == {"legacy.py"}
