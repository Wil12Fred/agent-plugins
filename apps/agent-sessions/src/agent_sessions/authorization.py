"""Shared authorization for signed agent-session identities."""
from __future__ import annotations

from agent_sessions import caller, core, routes
from agent_sessions import settings as settings_mod


def authorize(value: str | None, permission: str) -> str | None:
    settings = settings_mod.load()
    secret = caller.key(caller.key_path(settings.state_file), create=False)
    session = caller.verify(secret, value)
    if session is None:
        return None
    loaded = routes.load(settings, core.registry(settings).workers())
    for name, profile in loaded.profiles.items():
        if session == name or session.startswith(name + "-"):
            return session if bool(getattr(profile, permission, False)) else None
    return None
