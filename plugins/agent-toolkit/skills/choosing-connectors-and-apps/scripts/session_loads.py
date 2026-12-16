#!/usr/bin/env python3
"""List the account connectors (Claude Code) and apps (Codex) and which ones this project loads.

Claude Code lists only what the allowlists let through, so seeing the rest means allowing every
https server for one listing. That goes into the project's `.claude/settings.local.json` and the
file is put back exactly as it was, also when the listing fails. Nothing else is written, unless
`--on` or `--off` asks for one connector in this project.

Stdlib only: it is copied with its skill.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

EVERYTHING = {"serverUrl": "https://*/*"}
ROW = re.compile(r"^claude\.ai (?P<name>.+?): (?P<url>https://\S+)(?: \(\w+\))? - (?P<status>.+)$")
APP = re.compile(r"mcp__codex_apps__([a-z0-9_]+)")
Run = Callable[[list[str], Path], str]


class Refused(Exception):
    """Something this script will not guess or overwrite; the message says what to do."""


def run(argv: list[str], cwd: Path) -> str:
    """The program's output, without this session's variables changing what it lists."""
    hidden = ("CLAUDECODE", "ENABLE_CLAUDEAI_MCP_SERVERS")
    env = {k: v for k, v in os.environ.items() if k not in hidden}
    done = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    if done.returncode:
        raise Refused(f"{' '.join(argv)} failed: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def connectors(listing: str) -> list[dict[str, str]]:
    """The claude.ai rows of `claude mcp list`; other servers are the project's own."""
    return [m.groupdict() for line in listing.splitlines() if (m := ROW.match(line.strip()))]


@contextmanager
def everything_allowed(project: Path) -> Iterator[None]:
    """Allow every https server in the project's local settings, then restore the file's bytes."""
    folder, path = project / ".claude", project / ".claude/settings.local.json"
    if path.is_symlink() or folder.is_symlink():
        raise Refused(f"{path} goes through a link: list from another project")
    made_folder, before = not folder.exists(), path.read_bytes() if path.exists() else None
    try:
        settings: Any = json.loads(before) if before else {}
    except ValueError as exc:
        raise Refused(f"{path} is not valid JSON ({exc}): fix it first") from None
    allowed = settings.get("allowedMcpServers", []) if isinstance(settings, dict) else None
    if not isinstance(allowed, list):
        raise Refused(f"{path}: expected an object whose allowedMcpServers is a list")
    folder.mkdir(exist_ok=True)
    try:
        path.write_text(json.dumps({**settings, "allowedMcpServers": [*allowed, EVERYTHING]}))
        yield
    finally:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(before)
        if made_folder and not any(folder.iterdir()):
            folder.rmdir()


def claude(project: Path, go: Run = run) -> list[dict[str, Any]]:
    """Every connector of the account, each with whether this project loads it now."""
    on = {row["name"] for row in connectors(go(["claude", "mcp", "list"], project))}
    with everything_allowed(project):
        found = connectors(go(["claude", "mcp", "list"], project))
    return [{**row, "on": row["name"] in on} for row in found]


def switch(project: Path, url: str, on: bool) -> None:
    """Let the project load one connector, or stop it, in its own local settings. Only an exact
    entry is added or taken out: a wider one somebody wrote is not this script's to change."""
    if not re.fullmatch(r"https://[^\s*]+", url):
        raise Refused("give the connector's URL, as the list shows it")
    path = project / ".claude/settings.local.json"
    if path.is_symlink() or path.parent.is_symlink():
        raise Refused(f"{path} goes through a link: edit it by hand")
    try:
        settings: Any = json.loads(path.read_bytes()) if path.exists() else {}
    except ValueError as exc:
        raise Refused(f"{path} is not valid JSON ({exc}): fix it first") from None
    allowed = settings.get("allowedMcpServers", []) if isinstance(settings, dict) else None
    if not isinstance(allowed, list):
        raise Refused(f"{path}: expected an object whose allowedMcpServers is a list")
    kept = [one for one in allowed if one != {"serverUrl": url}]
    wider = [str(one["serverUrl"]) for one in kept if isinstance(one, dict) and "serverUrl" in one]
    if not on and (by := next((w for w in wider if fnmatch.fnmatchcase(url, w)), "")):
        raise Refused(f"{path} lets it through with {by!r}: take that out by hand")
    path.parent.mkdir(exist_ok=True)
    changed = {**settings, "allowedMcpServers": [*kept, {"serverUrl": url}] if on else kept}
    written = path.with_name(path.name + ".new")
    written.write_text(json.dumps(changed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    written.replace(path)


def ids(tree: object) -> Iterator[tuple[str, str]]:
    """Every (connector_id, connector_name) anywhere in Codex's tool cache."""
    if isinstance(tree, dict):
        if isinstance(tree.get("connector_id"), str):
            yield tree["connector_id"], str(tree.get("connector_name") or tree["connector_id"])
        for value in tree.values():
            yield from ids(value)
    elif isinstance(tree, list):
        for value in tree:
            yield from ids(value)


def codex(project: Path, home: Path, go: Run = run) -> list[dict[str, Any]]:
    """Every app of the account, each with whether this project loads it now."""
    probe = ["debug", "prompt-input", "hi"]
    on = set(APP.findall(go(["codex", *probe], project)))
    go(["codex", "--enable", "apps", *probe], project)  # fills the cache read below
    caches = sorted(
        (home / "cache/codex_apps_tools").glob("*.json"), key=lambda p: p.stat().st_mtime
    )
    if not caches:
        return []
    found = dict(ids(json.loads(caches[-1].read_text(encoding="utf-8"))))
    return [
        {"name": name, "id": key, "on": re.sub(r"[^a-z0-9]+", "_", name.lower()) in on}
        for key, name in sorted(found.items(), key=lambda item: item[1])
    ]


def show(title: str, rows: list[dict[str, Any]], key: str, empty: str) -> None:
    print(f"{title}\n" + (f"  {empty}" if not rows else ""), end="\n" if not rows else "")
    for row in rows:
        status = f"  [{row['status']}]" if "status" in row else ""
        print(f"  {'on ' if row['on'] else 'off'}  {row['name']}  {row[key]}{status}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--json", action="store_true")
    change = parser.add_mutually_exclusive_group()
    change.add_argument("--on", metavar="URL", help="let the project load this connector")
    change.add_argument("--off", metavar="URL", help="stop the project from loading it")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that the file is restored
    project = args.project.resolve()
    if args.on or args.off:
        try:
            switch(project, args.on or args.off, bool(args.on))
        except (Refused, OSError) as exc:
            print(exc, file=sys.stderr)
            return 1
        print("{}" if args.json else "Done: sessions started from now on follow it.")
        return 0
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    found: dict[str, Any] = {}
    failed = False
    looks: dict[str, Callable[[], list[dict[str, Any]]]] = {
        "claude": lambda: claude(project),
        "codex": lambda: codex(project, home),
    }
    for name, look in looks.items():
        if shutil.which(name) is None:
            found[name] = None
            continue
        try:
            found[name] = look()
        except (Refused, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            found[name], failed = None, True
            print(f"{name}: {exc}", file=sys.stderr)
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return int(failed)
    if found["claude"] is not None:
        none = (
            "none seen: no connector in the account, the project is not trusted, "
            "or a user setting turns all off"
        )
        show("Claude Code connectors", found["claude"], "url", none)
    if found["codex"] is not None:
        show(
            "Codex apps", found["codex"], "id", "none seen: not signed in, or no app in the account"
        )
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
