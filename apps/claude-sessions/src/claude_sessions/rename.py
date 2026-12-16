"""Naming a session, where Claude Code itself will show it."""

from __future__ import annotations

from opscore.errors import ApiError, ConfigError
from opscore.said import said

from claude_sessions import archive, live, restart, transcripts


def rename_session(sid: str, name: str) -> tuple[bool, str]:
    """Give a session a name, which Claude Code shows from then on.

    A closed one through the SDK. An open one keeps its own name and would write the old one
    back, so ``/rename`` is typed into its terminal; not when that would rename others too."""
    agents = live.agents()
    mine = next((a for a in agents if a.get("sessionId") == sid and a.get("pid")), None)
    if mine:
        if others := restart.linked_sessions(
            agents, sid, {str(mine.get("name") or "")} - {""}, None
        ):
            return False, said(
                "`{short}` shares its name with {count} more open session(s), and /rename would"
                " rename them too",
                "claude.rename_shared",
                short=sid[:8],
                count=len(others),
            )
        if live.prompt_open(sid):
            return False, live.prompt_is_open()
        sent, why = live.send_live(int(mine["pid"]), f"/rename {name}")
        if sent:
            return True, said(
                "✏️ `/rename {name}` typed into `{short}`, which is open",
                "claude.rename_typed",
                name=name,
                short=sid[:8],
            )
    elif transcripts.find_session(sid) is None:
        return False, said(
            "no transcript of `{short}` was found", "claude.archive_no_transcript", short=sid[:8]
        )
    else:
        try:
            archive._sdk("rename", sid, name)
        except (ApiError, ConfigError) as exc:
            why = f"{exc.message}. {exc.detail}" if exc.detail else exc.message
        else:
            return True, said(
                "✏️ session `{short}` is now «{name}»", "claude.renamed", short=sid[:8], name=name
            )
    return False, said(
        "could not rename `{short}`: {why}", "claude.rename_failed", short=sid[:8], why=why
    )
