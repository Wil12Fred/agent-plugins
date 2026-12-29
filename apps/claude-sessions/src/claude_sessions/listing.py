"""Claude sessions as uniform rows, live and closed."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from claude_sessions import archive, live, noted, paths, permissions, transcripts

OPENING = 1000
"""How much of the first message a row says: enough to tell that an agent opened the session."""


def shorten(text: str, limit: int = 100) -> str:
    """Collapse whitespace and truncate — a title is one line in a table or a card."""
    clean = " ".join((text or "").split())
    return clean[: limit - 3] + "..." if len(clean) > limit else clean


def _row(
    sid: str,
    *,
    status: str,
    started: str,
    title: str,
    project: str,
    pid: int | None,
    name: str = "",
    updated_at: float = 0.0,
    held: noted.Held = noted.Held(),  # noqa: B008 - frozen
    needs: dict[str, Any] | None = None,
    opening: str = "",
    running: dict[str, int] | None = None,
) -> dict[str, Any]:
    return {
        "engine": "claude",
        "sid": sid,
        "short": sid[:8],
        # The session's own name (`claude --name`, `/rename`, or Claude's auto name), from
        # `claude agents`: what other sessions address it by, e.g. ``support-worker``.
        "name": shorten(name) if name else "",
        "status": status,
        # What it needs of a person: `live.needs`. ``None``: nothing that is known.
        "needs": needs,
        # Its subagents and background commands that go on: `inside.running`. Only a live one's
        # are looked for; ``None``: none.
        "running": running,
        "started": started,
        "title": shorten(title),
        "opening": opening[:OPENING],
        "project": project,
        "pid": pid,
        "model": held.model,
        "effort": held.effort,
        "context_tokens": held.tokens,
        "context_window": held.window,
        "updated_at": updated_at,
    }


def _needs(state: dict[str, Any], lines: list[str] | None = None) -> dict[str, Any] | None:
    """What a running session needs of a person, with the call it asks permission for when that
    can be answered from here (:mod:`claude_sessions.permissions`)."""
    needs = live.needs(state)
    if needs and needs["open"] and needs["kind"] == "permission":
        call = permissions.asking(str(state.get("sessionId") or ""), state, lines)
        return {**needs, "permission": call} if call else needs
    return needs


def _transcript_mtime(sid: str, cwd: str) -> float:
    """When a Claude transcript last had a message, used for session recency ordering."""
    path = (
        paths.PROJECTS / (transcripts.encode_project(Path(cwd)) + f"/{sid}.jsonl") if cwd else None
    )
    return _said_or_written(path) if path else 0.0


def _said_or_written(path: Path) -> float:
    """The time of its last message; the file's own time only when it has none, as a session that
    has only just begun."""
    said = transcripts.said_at(path)
    if said is not None:
        return said
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _title_for(sid: str, cwd: str, titles: dict[str, str]) -> str:
    transcript = (
        paths.PROJECTS / (transcripts.encode_project(Path(cwd)) + f"/{sid}.jsonl") if cwd else None
    )
    if transcript and transcript.is_file():
        title = transcripts.ai_title(transcript) or transcripts.first_prompt(transcript)
        if title:
            return title
    return titles.get(sid) or "(untitled)"


def _held(sid: str) -> noted.Held:
    path = transcripts.find_session(sid)
    return noted.held(path) if path else noted.Held()


def list_sessions(
    *,
    project: Path | None = None,
    all_projects: bool = False,
    limit: int = 10,
    include_closed: bool = True,
    only: str = "",
) -> list[dict[str, Any]]:
    """Claude sessions as uniform rows; ``only``: the one of that full id, if it is listed.

    Live rows come from ``claude agents`` (authoritative status + pid); closed sessions
    are read from the transcripts and reported as ``closed`` with ``pid=None``, so a caller can
    tell "open in a terminal, injectable" from "saved, resumable only". One whose process runs
    out of sight, in the background or parked, is among the latter with its own status.
    """
    # Here: what it reads imports, through the activity, what imports this.
    from claude_sessions import inside

    titles = transcripts.history_titles()
    archived = archive.archived_sessions()
    rows: list[dict[str, Any]] = []
    want = str((project or Path.cwd()).resolve())

    states = live.session_files()
    agents = live.agents()
    tails: dict[str, list[str]] = {}

    def tail_for(sid: str, path: Path | None = None) -> list[str]:
        if sid not in tails:
            found = path or transcripts.find_session(sid)
            tails[sid] = transcripts.tail(found) if found else []
        return tails[sid]

    state_by_sid = {str(d["sessionId"]): d for d in states if d.get("sessionId")}
    for agent in sorted(agents, key=lambda a: a.get("startedAt", 0), reverse=True):
        if agent.get("kind") != "interactive":
            continue
        cwd = agent.get("cwd", "")
        if not all_projects and cwd != want:
            continue
        started_ms = agent.get("startedAt", 0) / 1000
        sid = agent.get("sessionId", "?")
        if only and sid != only:
            continue
        if sid in archived and not agent.get("pid"):
            continue
        found = transcripts.find_session(sid)
        lines = tail_for(sid, found)
        state = state_by_sid.get(sid)
        # Its turn is over and a command it left goes on: `claude agents` calls that busy, and a
        # session that only watches something looks at work for hours, with nothing to stop.
        # And one whose turn is over while a subagent of its goes on is `busy` in its own file.
        idle = bool(state and state.get("status") == "shell") or bool(
            state and state.get("status") == "busy" and transcripts.turn_over(lines)
        )
        rows.append(
            _row(
                sid,
                status="idle" if idle else agent.get("status", "?"),
                started=(
                    time.strftime("%m-%d %H:%M", time.localtime(started_ms)) if started_ms else "?"
                ),
                title=_title_for(sid, cwd, titles),
                project=cwd,
                pid=agent.get("pid"),
                name=(noted.given_name(found, lines) if found else "")
                or str(agent.get("name") or ""),
                updated_at=_transcript_mtime(sid, cwd),
                held=noted.held(found, lines) if found else noted.Held(),
                needs=_needs(state, lines) if state else None,
                opening=transcripts.first_prompt(found) if found else "",
                running=inside.running(sid) if agent.get("pid") else None,
            )
        )

    if not include_closed:
        return rows

    live_ids = {row["sid"] for row in rows}
    directories = (
        (
            [p for p in paths.PROJECTS.iterdir() if p.is_dir()]
            if all_projects
            else [paths.PROJECTS / transcripts.encode_project(Path(want))]
        )
        if paths.PROJECTS.is_dir()
        else []
    )
    behind = {d.get("sessionId"): d for d in live.session_files()}
    behind |= {a.get("sessionId"): a for a in agents if a.get("pid")}
    pids = {a.get("sessionId"): a.get("pid") for a in agents}
    files = [f for d in directories if d.is_dir() for f in d.glob(f"{only or '*'}.jsonl")]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    added = 0
    for path in files:
        if added >= limit:
            break
        sid = path.stem
        if sid in archived:
            continue
        if sid in live_ids:
            continue
        lines = tail_for(sid, path)
        state = behind.get(sid)
        rows.append(
            _row(
                sid,
                status=str(behind[sid].get("status") or "idle") if sid in behind else "closed",
                started=time.strftime("%m-%d %H:%M", time.localtime(path.stat().st_mtime)),
                title=titles.get(sid)
                or transcripts.ai_title(path)
                or transcripts.first_prompt(path)
                or "(untitled)",
                project=transcripts.session_cwd(path) or "",
                pid=pids.get(sid),
                name=noted.given_name(path, lines),
                updated_at=_said_or_written(path),
                held=noted.held(path, lines),
                needs=_needs(state, lines) if state else None,
                opening=transcripts.first_prompt(path),
            )
        )
        added += 1
    return rows


def archived_rows(limit: int = 10) -> list[dict[str, Any]]:
    """The archived sessions whose transcript is still there, newest first, as rows with
    ``status="archived"``: what can be brought back or deleted."""
    archived = archive.archived_sessions()
    if not archived or not paths.PROJECTS.is_dir():
        return []
    titles = transcripts.history_titles()
    files = [f for f in paths.PROJECTS.glob("*/*.jsonl") if f.stem in archived]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    rows = []
    for path in files[:limit]:
        lines = transcripts.tail(path)
        rows.append(
            _row(
                path.stem,
                status="archived",
                started=time.strftime("%m-%d %H:%M", time.localtime(path.stat().st_mtime)),
                title=titles.get(path.stem)
                or transcripts.ai_title(path)
                or transcripts.first_prompt(path)
                or "(untitled)",
                project=transcripts.session_cwd(path) or "",
                pid=None,
                name=noted.given_name(path, lines),
                updated_at=_said_or_written(path),
                held=noted.held(path, lines),
                opening=transcripts.first_prompt(path),
            )
        )
    return rows
