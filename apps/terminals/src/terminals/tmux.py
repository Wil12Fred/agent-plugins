"""tmux: typing into the pane that hosts a process, and named detached sessions."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from terminals.submit import Unsent, submit_settle


def find_pane(family: set[int]) -> str | None:
    if not shutil.which("tmux"):
        return None
    panes = subprocess.run(
        [
            "tmux",
            "list-panes",
            "-a",
            "-F",
            "#{pane_pid} #{session_name}:#{window_index}.#{pane_index}",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    for line in panes.splitlines():
        pane_pid, _, target = line.partition(" ")
        if pane_pid.isdigit() and int(pane_pid) in family:
            return target
    return None


@dataclass(frozen=True)
class TmuxPane:
    name: str = "tmux"

    def find(self, pid: int, family: set[int]) -> str | None:
        return find_pane(family)

    def describe(self, target: str) -> str:
        return f"tmux send-keys -t {target}"

    def send(self, target: str, message: str, unsent: Unsent | None) -> tuple[bool, str]:
        subprocess.run(["tmux", "send-keys", "-t", target, "-l", "--", message], check=False)
        time.sleep(submit_settle(message))
        subprocess.run(["tmux", "send-keys", "-t", target, "Enter"], check=False)
        return True, f"tmux:{target}"

    def interrupt(self, target: str) -> str:
        subprocess.run(["tmux", "send-keys", "-t", target, "Escape"], check=False)
        return f"tmux:{target} (ESC)"


PANE_WIDTH, PANE_HEIGHT = "200", "50"
"""A detached pane is 80x24 by default; wide enough that the footer is never cut."""
TMUX_TIMEOUT = 10


def available() -> bool:
    return shutil.which("tmux") is not None


# Targets: `=name` is an exact session match (a bare name is a prefix match, so
# "worker" would hit "worker-2"). Pane commands need `=name:` — measured: `capture-pane -t
# =name` answers "can't find pane: =name", which read as "no footer" and hid a Shift+Tab.
def _tmux(*args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return _exec(["tmux", *args], env)


def _run(argv: list[str], env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return _exec(argv, env)


def _exec(argv: list[str], env: Mapping[str, str] | None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, capture_output=True, text=True, timeout=TMUX_TIMEOUT, check=False, env=env
    )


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
    """True when the bridge runs as a systemd unit (``INVOCATION_ID``) and can make a scope."""
    return bool(os.environ.get("INVOCATION_ID")) and shutil.which("systemd-run") is not None


def launch_argv(
    name: str,
    cwd: str,
    argv: list[str],
    *,
    scoped: bool,
    environment: Mapping[str, str] | None = None,
    unset: Sequence[str] = (),
) -> list[str]:
    """The command that starts the detached worker session.

    Measured: the bridge's unit has ``KillMode=control-group``, so a tmux server it spawns
    lives in its cgroup and every restart of the bridge killed the worker with it. Under
    systemd the launch goes through its own transient scope (``systemd-run --user
    --scope``), which outlives the unit. If a tmux server is already running elsewhere,
    ``new-session`` simply joins it and the scope holds only the short-lived client.
    """
    tmux = ["tmux", "new-session", "-d", "-s", name, "-x", PANE_WIDTH, "-y", PANE_HEIGHT]
    # tmux servers keep the environment from when the server was first created;
    # inheriting the caller environment is therefore not enough for a restarted
    # worker. Pass the given values on the session itself.
    worker_env = dict(environment or {})
    for key, value in worker_env.items():
        tmux += ["-e", f"{key}={value}"]
    # ``env`` execs the command, so the pane's process is still the program itself.
    without = ["env", *[arg for name_ in unset for arg in ("-u", name_)]] if unset else []
    tmux += ["-c", cwd, *without, *argv]
    if not scoped:
        return tmux
    # A transient user scope inherits the user manager's environment, not the
    # bridge process environment. Forward the given values explicitly or the
    # worker loses the dynamically discovered Ollama context length.
    forwarded = [f"--setenv={key}={value}" for key, value in worker_env.items()]
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", *forwarded, *tmux]
