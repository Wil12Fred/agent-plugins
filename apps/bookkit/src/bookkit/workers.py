"""Batches of work for a model worker: ask, check by script, retry only what failed.

A worker is a folder of this repository's ``workers/<name>/``: its instructions (``<name>.md``),
the JSON schema its answer must follow (``<name>.schema.json``) and, for Claude, the settings
and MCP configuration that keep every tool away (``<name>.settings.json``, ``<name>.mcp.json``).
A request is one JSON document on the model's standard input; the answer is the schema's JSON.

:func:`run` sends batches of items, several at once; checks each item's entry with the caller's
``check`` (scripts, never a model); sends again only the items that failed, each with its
problems and its last entry, up to three attempts in all; and hands every entry that passed
(and, with ``keep_failed``, one that still fails after the third attempt) to ``write``. Items
are claimed (one file per item under ``state/claims``, created atomically) just before they are
sent, so several processes on the same work share it out and none sends an item twice."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ATTEMPTS = 3
TIMEOUT_S = 900
EMPTY_CWD = Path("/var/tmp/bookkit-workers")
STATE = Path("/var/tmp/bookkit-runs")
"""A run's requests, answers and claims, by default, under ``<STATE>/<what it narrates>``."""
"""The model runs in this empty folder (Codex needs one outside any repository)."""


@dataclass(frozen=True)
class Model:
    """``codex:<model>`` or ``claude:<model>``, with a reasoning effort or none."""

    engine: str
    name: str
    effort: str | None = None

    @classmethod
    def parse(cls, text: str, effort: str | None = None) -> Model:
        engine, _, name = text.partition(":")
        if engine not in ("codex", "claude") or not name:
            raise ValueError(f"a model is codex:<name> or claude:<name>, not {text!r}")
        return cls(engine, name, effort or None)

    def __str__(self) -> str:
        return f"{self.engine}:{self.name}" + (f" ({self.effort})" if self.effort else "")


def worker_dir(name: str, given: Path | None = None) -> Path:
    """The worker's folder: ``given``, or ``workers/<name>`` of the checkout bookkit runs from."""

    if given is not None:
        found = given
    else:
        here = Path(__file__).resolve()
        found = next(
            (up / "workers" / name for up in here.parents if (up / "workers" / name).is_dir()),
            Path("workers") / name,
        )
    if not (found / f"{name}.md").is_file() or not (found / f"{name}.schema.json").is_file():
        raise ValueError(f"no worker {name!r} at {found} (its {name}.md and {name}.schema.json)")
    return found


def ask(
    model: Model, worker: Path, request: dict[str, Any], keep: Path | None = None
) -> dict[str, Any] | None:
    """One request to the worker on ``model``; its answer, or None when there is none.

    ``keep``: where the request and the answer are kept (``<keep>.request.json`` and
    ``.answer.json``), for a reader of the run."""

    name = worker.name
    instructions = worker / f"{name}.md"
    schema = worker / f"{name}.schema.json"
    EMPTY_CWD.mkdir(parents=True, exist_ok=True)
    sent = json.dumps(request, ensure_ascii=False)
    if keep is not None:
        keep.parent.mkdir(parents=True, exist_ok=True)
        Path(f"{keep}.request.json").write_text(sent, encoding="utf-8")
    try:
        if model.engine == "codex":
            answer = _codex(model, instructions, schema, sent)
        else:
            answer = _claude(model, worker, instructions, schema, sent)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None
    if keep is not None and answer is not None:
        Path(f"{keep}.answer.json").write_text(
            json.dumps(answer, ensure_ascii=False), encoding="utf-8"
        )
    return answer


def _codex(model: Model, instructions: Path, schema: Path, sent: str) -> dict[str, Any] | None:
    with tempfile.TemporaryDirectory(prefix="bookkit-") as scratch:
        out = Path(scratch) / "answer.json"
        command = ["codex", "exec", "-m", model.name]
        if model.effort:
            command += ["-c", f"model_reasoning_effort={model.effort}"]
        command += [
            "-c",
            f"model_instructions_file={instructions}",
            "-c",
            "features.memories=false",
            "--output-schema",
            str(schema),
            "-s",
            "read-only",
            "--skip-git-repo-check",
            "-C",
            str(EMPTY_CWD),
            "-o",
            str(out),
            "-",
        ]
        subprocess.run(
            command,
            input=sent,
            capture_output=True,
            text=True,
            cwd=EMPTY_CWD,
            timeout=TIMEOUT_S,
            check=False,
        )
        if not out.is_file():
            return None
        answer = json.loads(out.read_text(encoding="utf-8"))
        return answer if isinstance(answer, dict) else None


def _claude(
    model: Model, worker: Path, instructions: Path, schema: Path, sent: str
) -> dict[str, Any] | None:
    name = worker.name
    command = ["claude", "-p", "--model", model.name]
    if model.effort:
        command += ["--effort", model.effort]
    command += [
        "--output-format",
        "json",
        "--json-schema",
        schema.read_text(encoding="utf-8"),
        "--system-prompt",
        instructions.read_text(encoding="utf-8"),
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(worker / f"{name}.mcp.json"),
        "--setting-sources",
        "project",
        "--settings",
        str(worker / f"{name}.settings.json"),
        "--permission-mode",
        "dontAsk",
    ]
    done = subprocess.run(
        command,
        input=sent,
        capture_output=True,
        text=True,
        cwd=EMPTY_CWD,
        timeout=TIMEOUT_S,
        check=False,
    )
    told = json.loads(done.stdout)
    answer = told.get("structured_output") or json.loads(told["result"])
    return answer if isinstance(answer, dict) else None


class Claims:
    """One file per item being worked on, under ``folder``: created atomically, so that two
    processes never take the same item; released once the item is done (written or not), so a
    later run may take it again. A claim whose process has died is taken over."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _file(self, key: str) -> Path:
        return self.folder / re.sub(r"[^A-Za-z0-9.-]", "_", key)[:200]

    def take(self, key: str) -> bool:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._file(key)
        for _ in range(2):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if _alive(path):
                    return False
                path.unlink(missing_ok=True)  # its process died: the item is free again
                continue
            os.write(fd, f"{os.getpid()} {dt.datetime.now():%H:%M:%S}\n".encode())
            os.close(fd)
            return True
        return False

    def release(self, key: str) -> None:
        self._file(key).unlink(missing_ok=True)


def _alive(claim: Path) -> bool:
    """Whether the process that wrote ``claim`` still runs (an unreadable claim counts as live)."""

    try:
        pid = int(claim.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass
class Outcome:
    """What became of one item: ``attempts`` made, and the problems left (none: it passed)."""

    key: str
    attempts: int
    problems: list[str] = field(default_factory=list)
    written: bool = False


@dataclass
class Job:
    """The work of one run. ``request(items)`` is the request for a batch, each item given as
    ``{..., "attempt", "problems", "previous"}``; ``entries(answer)`` the answer's entries by key;
    ``check(item, entry)`` its problems; ``write(item, entry)`` keeps it."""

    worker: Path
    model: Model
    key: Callable[[dict[str, Any]], str]
    request: Callable[[list[dict[str, Any]]], dict[str, Any]]
    entries: Callable[[dict[str, Any]], dict[str, Any]]
    check: Callable[[dict[str, Any], Any], list[str]]
    write: Callable[[dict[str, Any], Any], None]
    state: Path
    log: Callable[[str], None] = print
    keep_failed: bool = True
    """An entry that still fails after the last attempt is written (a book's section), or not."""
    wanted: Callable[[dict[str, Any]], bool] | None = None
    """Asked just before an item is taken: False when it needs no work any more (another run did
    it since this one listed it)."""


def batch(job: Job, items: list[dict[str, Any]], tag: str) -> list[Outcome]:
    """One batch, with its retries."""

    pending = [{**item, "attempt": 1, "problems": [], "previous": None} for item in items]
    outcomes: list[Outcome] = []
    for attempt in range(1, ATTEMPTS + 1):
        answer = ask(
            job.model, job.worker, job.request(pending), job.state / "runs" / f"{tag}-a{attempt}"
        )
        by_key = job.entries(answer) if answer is not None else {}
        retry = []
        for item in pending:
            key = job.key(item)
            entry = by_key.get(key)
            problems = ["no entry for this item"] if entry is None else job.check(item, entry)
            last = attempt == ATTEMPTS
            if entry is not None and (not problems or (last and job.keep_failed)):
                job.write(item, entry)
                outcomes.append(Outcome(key, attempt, problems, written=True))
            elif last:
                outcomes.append(Outcome(key, attempt, problems))
            else:
                retry.append(
                    {**item, "attempt": attempt + 1, "problems": problems, "previous": entry}
                )
        pending = retry
        if not pending:
            break
    passed = sum(1 for one in outcomes if not one.problems)
    job.log(f"{tag}: {passed}/{len(items)} passed")
    return outcomes


def run(
    job: Job,
    groups: Iterable[list[dict[str, Any]]],
    workers: int = 4,
    until: dt.datetime | None = None,
    name: str = "b",
) -> list[Outcome]:
    """Every batch of ``groups``, ``workers`` at once, until ``until`` (no batch starts after it).
    Items another process has taken are left out."""

    if workers < 1:
        raise ValueError("--workers must be at least 1")
    claims = Claims(job.state / "claims")
    seats = threading.Semaphore(workers)
    results: list[Outcome] = []
    with ThreadPoolExecutor(workers) as pool:
        futures = []
        for number, group in enumerate(groups, 1):
            seats.acquire()
            if until is not None and dt.datetime.now() >= until:
                seats.release()
                job.log("deadline reached: no more batches")
                break
            mine = [
                item
                for item in group
                if (job.wanted is None or job.wanted(item)) and claims.take(job.key(item))
            ]
            if not mine:
                seats.release()
                continue
            future = pool.submit(_claimed, job, claims, mine, f"{name}-{os.getpid()}-{number:04d}")
            future.add_done_callback(lambda _done: seats.release())
            futures.append(future)
        for future in futures:
            results += future.result()
    return results


def _claimed(job: Job, claims: Claims, items: list[dict[str, Any]], tag: str) -> list[Outcome]:
    """A batch of claimed items; its claims released however it ends. A batch that fails reports
    its items as not written, and the run goes on."""

    try:
        return batch(job, items, tag)
    except Exception as exc:  # noqa: BLE001 - one batch's failure must not lose the others
        job.log(f"{tag}: the batch failed: {exc}")
        return [Outcome(job.key(item), 0, [f"the batch failed: {exc}"]) for item in items]
    finally:
        for item in items:
            claims.release(job.key(item))


def deadline(text: str | None) -> dt.datetime | None:
    """``HH:MM`` today (tomorrow when it is more than 12 hours behind), or None."""

    if not text:
        return None
    try:
        hours, minutes = (int(part) for part in text.split(":"))
        if not (0 <= hours <= 23 and 0 <= minutes <= 59):
            raise ValueError
    except ValueError:
        raise ValueError(f"--until takes HH:MM, not {text!r}") from None
    now = dt.datetime.now()
    when = now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    return when + dt.timedelta(days=1) if when < now - dt.timedelta(hours=12) else when
