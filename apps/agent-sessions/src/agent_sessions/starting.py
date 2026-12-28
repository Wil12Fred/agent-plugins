"""Starting a worker: which session of a profile, whether there is room for it, and the launch.

Shared by ``agent-sessions workers start`` and by what a client starts (:mod:`managed`).
"""

from __future__ import annotations

import secrets
from contextlib import nullcontext

from opscore.errors import ValidationError

from agent_sessions.ports import Outcome
from agent_sessions.queue import AlertStore
from agent_sessions.routes import Profile, Routes, Worker

LETTERS = "bcdfghjkmnpqrstvwxz23456789"
"""No vowels and nothing read as something else: a suffix is never a word, nor misread."""
SUFFIX = 4


def known(routes: Routes, store: AlertStore) -> dict[str, Worker]:
    """Every session there is to manage, those started by name from a profile included."""
    return routes.workers(store.instances(), store.engines())


def running(worker: Worker, store: AlertStore, grace: float) -> bool:
    """Whether a session of it is up: launched within the grace (it may not be listed yet), or
    the next hand-over would not have to launch it."""
    ago = store.since_launch(worker.session)
    if ago is not None and 0 <= ago < grace:
        return True
    try:
        step = worker.runtime.inspect(worker.spec, store.worker_record(worker.session))
    except Exception:  # noqa: BLE001 - one that cannot be read counts as up: never one too many
        return True
    return step.action != "launch"


def free_name(profile: Profile, taken: dict[str, Worker]) -> str:
    """A name no session of the profile has. At random: a count would give a name again once its
    session was archived, and with it whatever was said of the first."""
    while True:
        name = f"{profile.name}-{''.join(secrets.choice(LETTERS) for _ in range(SUFFIX))}"
        if name not in taken:
            return name


def on_engine(
    routes: Routes, store: AlertStore, profile: str, session: str, engine: str, grace: float
) -> Worker:
    """Session ``session`` of ``profile`` on ``engine``: refused while it runs on another, which
    would leave that one running unseen."""
    declared = routes.profiles[profile]
    if engine not in declared.engines:
        raise ValidationError(
            f"profile {profile!r} has no launch keys for engine {engine!r}",
            detail=f"its engines: {', '.join(sorted(declared.engines))}; add "
            f"[profile.{profile}.{engine}] to the routes file",
        )
    current = known(routes, store).get(session)
    if current is not None and current.runtime.key != engine and running(current, store, grace):
        raise ValidationError(
            f"{session!r} is running on {current.runtime.key!r}: stop it first to start it on "
            f"{engine!r}"
        )
    return declared.instance(session, engine)


def of_profile(
    routes: Routes,
    there: dict[str, Worker],
    name: str,
    session: str | None,
) -> tuple[str, Worker]:
    """The session ``session`` of profile ``name``, refused when it cannot be one of its. Without
    a name: the only one it has, or a new one of several."""
    declared = routes.profiles.get(name)
    if declared is None:
        raise ValidationError(
            f"{name!r} is not a profile; declared: {sorted(routes.profiles)}",
            detail="declare it as [profile.<name>] in the routes file",
        )
    if declared.keyed is not None:
        raise ValidationError(
            f"profile {name!r} is keyed: its sessions start when a channel's key writes",
            detail="one session per key, started by the channel that serves them",
        )
    chosen = session or (name if declared.instances == 1 else free_name(declared, there))
    if not declared.may_name(chosen):
        raise ValidationError(
            f"{chosen!r} cannot be a session of profile {name!r}",
            detail=f"its sessions are named {name!r} or {name}-<more>",
        )
    if chosen in there and there[chosen].profile != name:
        raise ValidationError(f"{chosen!r} is already a session of {there[chosen].profile!r}")
    return chosen, there.get(chosen) or declared.instance(chosen)


def room(
    routes: Routes,
    store: AlertStore,
    there: dict[str, Worker],
    name: str,
    session: str,
    grace: float,
) -> None:
    """Refuse when profile ``name`` already runs as many sessions as it may, ``session`` aside."""
    limit = routes.profiles[name].instances
    up = sorted(
        s
        for s, w in there.items()
        if w.profile == name and s != session and running(w, store, grace)
    )
    if len(up) >= limit:
        raise ValidationError(
            f"profile {name!r} already has {len(up)} session(s) running, its limit "
            f"(instances = {limit}): {', '.join(up)}",
            detail="stop one, or raise `instances` in its profile",
        )


def launch(
    routes: Routes,
    store: AlertStore,
    name: str,
    worker: Worker,
    grace: float,
    *,
    profile: str = "",
    engine: str = "",
    prompt: str = "",
) -> tuple[Worker, Outcome]:
    """Start session ``name`` unless it runs. ``profile``: the one whose count is checked, when
    it is one of several; ``prompt``: what it is told first."""
    # Counting and launching under one lock per profile: two starts at once would both
    # find room for one more.
    with store.profile_lock(profile) if profile else nullcontext():
        if profile:
            if engine:
                # Again under the lock: another start may have moved it meanwhile.
                worker = on_engine(routes, store, profile, name, engine, grace)
                if store.engines().get(name, "") not in ("", engine):
                    store.reset_worker(name)
            # Read again under the lock: another start may have added one meanwhile.
            room(routes, store, known(routes, store) | {name: worker}, profile, name, grace)
        # The service's lock too: deciding together, both would start the worker.
        with store.worker_lock(name):
            ago = store.since_launch(name)
            recent = ago is not None and 0 <= ago < grace
            record = store.worker_record(name)
            try:
                if prompt:
                    outcome = worker.runtime.deliver(worker.spec, record, prompt, recent=recent)
                else:
                    outcome = worker.runtime.ensure(worker.spec, record, recent=recent)
            except Exception as exc:  # noqa: BLE001 - one worker that fails is an outcome
                outcome = Outcome("error", f"worker failed: {exc}")
            if outcome.record is not None:
                store.remember_worker(name, outcome.record)
            if outcome.launched:
                store.remember_launch(name)
            if profile and (outcome.ok or outcome.launched or outcome.record is not None):
                # Anything that may be running is counted: only a start that did nothing
                # leaves no session behind.
                # The engine itself, not "the profile's": editing the profile's `engine`
                # must not move a session that runs.
                store.remember_instance(name, profile, worker.runtime.key)
    return worker, outcome
