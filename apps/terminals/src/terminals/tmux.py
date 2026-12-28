"""tmux: typing into the pane that hosts a process, and named detached sessions."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from opscore.said import said

from terminals import config
from terminals.submit import Unsent, submit_settle

PANE_FORMAT = "#{pane_pid} #{session_name}:#{window_index}.#{pane_index}"


def find_pane(family: set[int]) -> str | None:
    if not shutil.which("tmux"):
        return None
    try:
        listed = _exec(["tmux", "list-panes", "-a", "-F", PANE_FORMAT], None)
    except subprocess.TimeoutExpired:
        return None
    for line in listed.stdout.splitlines():
        pane_pid, _, target = line.partition(" ")
        if pane_pid.isdigit() and int(pane_pid) in family:
            return target
    return None


@dataclass(frozen=True)
class TmuxPane:
    name: str = "tmux"

    def available(self) -> bool:
        return available()

    def find(self, pid: int, family: set[int]) -> str | None:
        return find_pane(family)

    def describe(self, target: str) -> str:
        return f"tmux send-keys -t {target}"

    def send(self, target: str, message: str, unsent: Unsent | None) -> tuple[bool, str]:
        return self.send_pieces(target, [message], unsent)

    def send_pieces(
        self, target: str, typed: Sequence[str], unsent: Unsent | None
    ) -> tuple[bool, str]:
        message = "".join(typed)
        for keys in [["-l", "--", piece] for piece in typed] + [["Enter"]]:
            if keys == ["Enter"]:
                time.sleep(submit_settle(message))
            if problem := self._keys(target, *keys):
                return False, said(
                    "tmux refused the keys for {target}: {why}",
                    "terminals.tmux_refused",
                    target=target,
                    why=problem,
                )
        return True, f"tmux:{target}"

    def interrupt(self, target: str) -> str:
        if problem := self._keys(target, "Escape"):
            raise OSError(f"tmux refused the key for {target}: {problem}")
        return f"tmux:{target} (ESC)"

    def press(self, target: str, keys: str) -> str:
        if problem := self._keys(target, "-l", "--", keys):
            raise OSError(f"tmux refused the keys for {target}: {problem}")
        return f"tmux:{target}"

    def screen(self, target: str) -> str:
        try:
            shown = _exec(["tmux", "capture-pane", "-p", "-t", target], None)
        except subprocess.TimeoutExpired:
            return ""
        return shown.stdout if shown.returncode == 0 else ""

    def open(self, command: str, cwd: object, name: str) -> str:
        """Start a detached named tmux session with the supplied shell command."""
        argv = shlex.split(command)
        ok, info = Tmux().launch(name, str(cwd), argv)
        if not ok:
            raise OSError(info or f"tmux refused session {name!r}")
        return f"tmux:{name}"

    def _keys(self, target: str, *keys: str) -> str:
        """Press keys in a pane; the reason when tmux did not."""
        try:
            done = _exec(["tmux", "send-keys", "-t", target, *keys], None)
        except subprocess.TimeoutExpired as exc:
            return f"no answer in {exc.timeout:g}s"
        if done.returncode == 0:
            return ""
        return (done.stderr or "").strip() or f"exit {done.returncode}"


def available() -> bool:
    return shutil.which("tmux") is not None


# Targets: `=name` is an exact session match (a bare name is a prefix match, so
# "build" would hit "build-2"). Pane commands need `=name:` — measured: `capture-pane -t
# =name` answers "can't find pane: =name", which read as "no footer" and hid a Shift+Tab.
def _tmux(*args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return _exec(["tmux", *args], env)


def _run(argv: list[str], env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return _exec(argv, env)


def _exec(argv: list[str], env: Mapping[str, str] | None) -> subprocess.CompletedProcess[str]:
    limit = config.current().tmux_timeout
    return subprocess.run(argv, capture_output=True, text=True, timeout=limit, check=False, env=env)


def parse_tmux_env(text: str) -> dict[str, str]:
    """``tmux show-environment`` output as a dict; ``-VAR`` (marked removed) lines are skipped."""
    env: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("-") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key] = value
    return env


def _no_server(stderr: str) -> bool:
    return "no server running" in stderr or "error connecting to" in stderr


def _nothing_private(_name: str) -> bool:
    return False


@dataclass
class Tmux:
    """Named, detached tmux sessions; replaced by a fake in tests."""

    environment: Callable[[], Mapping[str, str]] = dict
    """Extra variables for the sessions it launches."""
    private: Callable[[str], bool] = _nothing_private
    """Variables of the launcher that no launched session may inherit."""
    always_private: tuple[str, ...] = ()
    """Private names removed even when the launcher does not have them: the pane's environment
    comes from the tmux server's *global* one, which keeps whatever first started it."""

    def private_vars(self, environ: Mapping[str, str]) -> list[str]:
        """The private names in ``environ``, sorted. Names only, never values."""
        return sorted(n for n in environ if self.private(n))

    def clean_environ(self, environ: Mapping[str, str]) -> dict[str, str]:
        return {k: v for k, v in environ.items() if not self.private(k)}

    def exists(self, name: str) -> bool:
        return _tmux("has-session", "-t", f"={name}").returncode == 0

    def pane_pid(self, name: str) -> int | None:
        out = _tmux("list-panes", "-t", f"={name}:", "-F", "#{pane_pid}").stdout.split()
        return int(out[0]) if out and out[0].isdigit() else None

    def capture(self, name: str) -> str:
        return _tmux("capture-pane", "-p", "-t", f"={name}:").stdout

    def kill(self, name: str) -> bool:
        return _tmux("kill-session", "-t", f"={name}").returncode == 0

    def global_env(self) -> dict[str, str] | None:
        """The tmux server's global environment; ``None`` when no server is running."""
        listed = _tmux("show-environment", "-g")
        return parse_tmux_env(listed.stdout) if listed.returncode == 0 else None

    def scrub_global_env(self) -> tuple[list[str], str]:
        """Remove the private variables from the server's global environment.

        Returns ``(removed names, error)``; an error never raises — a launch must not be
        blocked by it, and the caller reports it. No server running is not an error: there
        is nothing for a new session to inherit, and the server this launch starts is built
        from a clean environment.
        """
        listed = _tmux("show-environment", "-g")
        if listed.returncode != 0:
            err = (listed.stderr or "").strip()
            return [], "" if _no_server(err) else f"show-environment -g: {err or 'failed'}"
        removed: list[str] = []
        failed: list[str] = []
        for var in self.private_vars(parse_tmux_env(listed.stdout)):
            done = _tmux("set-environment", "-gu", var).returncode == 0
            (removed if done else failed).append(var)
        return removed, f"set-environment -gu failed for {failed}" if failed else ""

    def launch(self, name: str, cwd: str, argv: list[str]) -> tuple[bool, str]:
        self.scrub_global_env()  # best effort here; a restart reports its outcome
        given = dict(self.environment())
        # An interactive TUI may refuse TERM=dumb. A detached tmux pane always provides
        # this terminal type, even when the launcher runs under systemd.
        given["TERM"] = "tmux-256color"
        hidden = set(self.always_private) | set(self.private_vars(os.environ))
        full = launch_argv(
            name,
            cwd,
            argv,
            scoped=_under_systemd(),
            environment=given,
            unset=sorted(hidden - set(given)),
        )
        # Both paths go through a module-level runner the tests replace, so no unit test can
        # ever start a real tmux. If this call starts the tmux server, the server's global
        # environment is built from the one passed here.
        env = self.clean_environ(os.environ)
        result = _tmux(*full[1:], env=env) if full[0] == "tmux" else _run(full, env=env)
        return result.returncode == 0, (result.stderr or result.stdout).strip()


def _under_systemd() -> bool:
    """True when the caller runs as a systemd unit (``INVOCATION_ID``) and can make a scope."""
    return bool(os.environ.get("INVOCATION_ID")) and shutil.which("systemd-run") is not None


COMMAND_LIMIT = 12_000
"""Bytes of command a launch passes to tmux as arguments. tmux refuses a command longer than
about 16 KB ("command too long": 15 KB passed, 17 KB refused, measured with tmux 3.5); the
margin covers the session options added around it."""


def _short(argv: list[str], name: str) -> list[str]:
    """``argv`` unchanged when it fits; otherwise a script that removes itself and ``exec``\s it.

    A long argument (an agent profile passed at launch) must not stop a worker from starting.
    The script is the user's alone (0700), and ``exec`` keeps the pane's process the program
    itself, so what reads its command line later still sees every argument."""
    if len(shlex.join(argv).encode()) <= COMMAND_LIMIT:
        return argv
    folder = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "terminals"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=f"{name}-", suffix=".sh", dir=folder)
    with os.fdopen(handle, "w", encoding="utf-8") as script:
        script.write(f'#!/bin/sh\nrm -f -- "$0"\nexec {shlex.join(argv)}\n')
    os.chmod(path, 0o700)
    return ["/bin/sh", path]


def launch_argv(
    name: str,
    cwd: str,
    argv: list[str],
    *,
    scoped: bool,
    environment: Mapping[str, str] | None = None,
    unset: Sequence[str] = (),
) -> list[str]:
    """The command that starts the detached session.

    Measured: a unit with ``KillMode=control-group`` keeps a tmux server it spawns
    in its cgroup, and every restart of the unit killed the session with it. Under
    systemd the launch goes through its own transient scope (``systemd-run --user
    --scope``), which outlives the unit. If a tmux server is already running elsewhere,
    ``new-session`` simply joins it and the scope holds only the short-lived client.
    """
    now = config.current()
    # A detached pane is 80x24 unless told otherwise: the configured size is wide enough that
    # a program's footer is never cut.
    size = ["-x", str(now.pane_width), "-y", str(now.pane_height)]
    tmux = ["tmux", "new-session", "-d", "-s", name, *size]
    # tmux servers keep the environment from when the server was first created;
    # inheriting the caller environment is therefore not enough for a restarted
    # program. Pass the given values on the session itself.
    given = dict(environment or {})
    for key, value in given.items():
        tmux += ["-e", f"{key}={value}"]
    # ``env`` execs the command, so the pane's process is still the program itself.
    without = ["env", *[arg for name_ in unset for arg in ("-u", name_)]] if unset else []
    tmux += ["-c", cwd, *_short([*without, *argv], name)]
    if not scoped:
        return tmux
    # A transient user scope inherits the user manager's environment, not the
    # calling process environment, so the given values are forwarded explicitly.
    forwarded = [f"--setenv={key}={value}" for key, value in given.items()]
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", *forwarded, *tmux]
