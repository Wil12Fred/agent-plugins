"""Two questions the API answers only in many calls: a group's repositories, and my reviews.

``repos``: every project of some groups, subgroups included, and whether a clone of it sits in
a local directory. ``reviews``: the merge requests a person reviewed in a period, rebuilt from
their contribution events (a comment, an approval) because GitLab keeps no list of them.

Both are reads, and both take every project-specific value as an argument; the defaults come
from ``.gitlabctl.toml`` (:mod:`gitlabctl.project`), never from here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from opscore.errors import ApiError, ConfigError, NotFoundError, ValidationError
from opscore.rest import Call

from gitlabctl.endpoints import PREFIX

MR_READERS = 8
Fetch = Callable[[Call, bool], Any]
"""Sends a GET; ``True`` follows every page and joins them."""


def _get(path: str, what: str, **params: str) -> Call:
    return Call("GET", PREFIX + path, what, params=params)


def _encoded(path_or_id: str | int) -> str:
    return quote(str(path_or_id), safe="")


# --- repos ------------------------------------------------------------------
def clones(workspace: Path) -> dict[str, Path]:
    """The directories directly under ``workspace`` that are git clones, by lower-case name."""
    if not workspace.is_dir():
        raise NotFoundError(f"the workspace is not a directory: {workspace}")
    return {
        child.name.lower(): child
        for child in sorted(workspace.iterdir())
        if child.is_dir() and (child / ".git").exists()
    }


def repos(
    fetch: Fetch,
    groups: Sequence[str],
    *,
    workspace: Path | None = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    """One row per project of ``groups`` and their subgroups, sorted by full path.

    A project is cloned when ``workspace`` holds a git clone named like its path, compared
    without case. The clone URL is the SSH one GitLab reports, as it reports it.
    """
    if not groups:
        raise ConfigError(
            "no group: pass --group",
            detail="or list them in .gitlabctl.toml as [repos] groups = [...]",
        )
    local = clones(workspace) if workspace is not None else None
    rows: dict[int, dict[str, Any]] = {}
    for group in groups:
        # with_shared defaults to true: projects of other namespaces shared into the group.
        params = {
            "include_subgroups": "true",
            "with_shared": "false",
            "order_by": "path",
            "sort": "asc",
        }
        if not include_archived:
            params["archived"] = "false"
        found = fetch(
            _get(f"/groups/{_encoded(group)}/projects", f"list the projects of {group}", **params),
            True,
        )
        if not isinstance(found, list):
            raise ApiError(f"the projects of {group} are not a list")
        for project in found:
            path = str(project.get("path") or "")
            row: dict[str, Any] = {
                "group": group,
                "project": project.get("path_with_namespace"),
                "name": project.get("name"),
                "archived": bool(project.get("archived")),
                "default_branch": project.get("default_branch"),
                "ssh_url": project.get("ssh_url_to_repo"),
                "web_url": project.get("web_url"),
            }
            if local is not None:
                clone = local.get(path.lower())
                row["cloned"] = clone is not None
                row["clone"] = str(clone) if clone else None
            rows.setdefault(int(project.get("id") or 0), row)  # a group listed twice, once
    return sorted(rows.values(), key=lambda r: str(r["project"]).lower())


def markdown(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> str:
    """A markdown table, ``|`` in a value escaped."""

    def cell(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "yes" if value else "no"
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(cell(row.get(c)) for c in columns) + " |" for row in rows]
    return "\n".join(lines)


# --- reviews ----------------------------------------------------------------
def day(value: str, flag: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"{flag} is a date, YYYY-MM-DD: {value!r}") from None


def ticket_regex(pattern: str | None, source: str = "--ticket-pattern") -> re.Pattern[str] | None:
    """``pattern`` compiled; ``source`` says where it came from, for the error that fixes it."""
    if pattern is None:
        return None
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValidationError(f"the ticket pattern from {source} does not compile: {exc}") from None


def tickets(regex: re.Pattern[str] | None, *texts: Any) -> list[str]:
    """Every match of ``regex`` in ``texts``, first seen first, once each. None without one."""
    if regex is None:
        return []
    found: dict[str, None] = {}
    for text in texts:
        for match in regex.finditer(str(text or "")):
            found.setdefault(match.group(0), None)
    return list(found)


@dataclass
class Activity:
    project_id: int
    iid: int
    first: str
    last: str
    actions: set[str] = field(default_factory=set)


def _touch(
    found: dict[tuple[int, int], Activity], project: int, iid: int, at: str, act: str
) -> None:
    held = found.get((project, iid))
    if held is None:
        found[(project, iid)] = Activity(project, iid, at, at, {act})
        return
    held.first, held.last = min(held.first, at), max(held.last, at)
    held.actions.add(act)


def activity(events: Iterable[Mapping[str, Any]]) -> dict[tuple[int, int], Activity]:
    """The merge requests the events commented on or approved, each with its first and last
    time. A comment on anything else (an issue, a commit) is not a review."""
    found: dict[tuple[int, int], Activity] = {}
    for event in events:
        project, at = event.get("project_id"), str(event.get("created_at") or "")
        action = str(event.get("action_name") or "")
        if not isinstance(project, int):
            continue
        note = event.get("note")
        if action == "commented on" and isinstance(note, Mapping):
            if note.get("noteable_type") == "MergeRequest" and note.get("noteable_iid"):
                _touch(found, project, int(note["noteable_iid"]), at, "commented")
        elif (
            action == "approved"
            and event.get("target_type") == "MergeRequest"
            and event.get("target_iid")
        ):
            _touch(found, project, int(event["target_iid"]), at, "approved")
    return found


def reviews(
    fetch: Fetch,
    *,
    since: date,
    until: date | None = None,
    pattern: re.Pattern[str] | None = None,
    warn: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    """The merge requests the token's user reviewed between ``since`` and ``until`` (both
    included), excluding the ones they authored, latest activity first."""
    if until is not None and until < since:
        raise ValidationError("--until is before --since")
    me = fetch(_get("/user", "read the token's user"), False)
    if not isinstance(me, Mapping) or not isinstance(me.get("id"), int):
        raise ApiError("GitLab did not say who the token belongs to")
    # GitLab's `after` and `before` exclude the day they name.
    window = {"after": (since - timedelta(days=1)).isoformat(), "sort": "asc"}
    if until is not None:
        window["before"] = (until + timedelta(days=1)).isoformat()
    events: list[Mapping[str, Any]] = []
    for action in ("commented", "approved"):
        found = fetch(
            _get(f"/users/{me['id']}/events", f"list the {action} events", action=action, **window),
            True,
        )
        if not isinstance(found, list):
            raise ApiError(f"the {action} events are not a list")
        events.extend(e for e in found if isinstance(e, Mapping))
    touched = list(activity(events).values())

    skipped: list[dict[str, Any]] = []

    def read(item: Activity) -> Any:
        """One merge request, or ``None`` with the reason recorded: one that is gone or failing
        must not cost the others their answer. A refused token (401/403), a guard or missing
        configuration is not about one merge request: it stops the run with its own exit code."""
        path = f"/projects/{item.project_id}/merge_requests/{item.iid}"
        try:
            return fetch(_get(path, f"read merge request !{item.iid}"), False)
        except (NotFoundError, ApiError) as exc:  # UpstreamTimeoutError is an ApiError
            reason = "gone or hidden" if isinstance(exc, NotFoundError) else exc.message
            skipped.append({"project_id": item.project_id, "iid": item.iid, "reason": reason})
            warn(f"merge request !{item.iid} of project {item.project_id} skipped: {reason}")
            return None

    # One GET per merge request, and a month of reviews is a hundred of them: a few at once.
    with ThreadPoolExecutor(max_workers=MR_READERS) as pool:
        found_mrs = list(pool.map(read, touched))
    if touched and len(skipped) == len(touched):
        raise ApiError(
            f"none of the {len(touched)} merge requests could be read",
            body=f"the first: {skipped[0]['reason']}",
        )
    rows: list[dict[str, Any]] = []
    own = 0
    for item, mr in zip(touched, found_mrs, strict=True):
        if not isinstance(mr, Mapping):
            continue
        if (mr.get("author") or {}).get("id") == me["id"]:
            own += 1
            continue
        full = str((mr.get("references") or {}).get("full") or "")
        rows.append(
            {
                "project": full.rpartition("!")[0] or str(item.project_id),
                "iid": item.iid,
                "title": mr.get("title"),
                "url": mr.get("web_url"),
                "state": mr.get("state"),
                "first_activity": item.first,
                "last_activity": item.last,
                "actions": sorted(item.actions),
                "tickets": tickets(
                    pattern, mr.get("title"), mr.get("source_branch"), mr.get("description")
                ),
            }
        )
    rows.sort(key=lambda r: str(r["last_activity"]), reverse=True)
    return {
        "user": me.get("username"),
        "since": since.isoformat(),
        "until": until.isoformat() if until else None,
        "count": len(rows),
        "authored_skipped": own,
        "skipped": sorted(skipped, key=lambda r: (r["project_id"], r["iid"])),
        "merge_requests": rows,
    }
