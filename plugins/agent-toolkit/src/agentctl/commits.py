"""Each commit says which spec it worked on, and a protected branch can wait for the spec.

The policy is the repository's own, in the `[commits]` table of `.agent-rules.toml`; nothing is
checked where there is none. `docs/commits-and-specs.md` is the guide. Three callers:

- the `commit-msg` hook checks one message against what is staged;
- the `pre-push` hook checks what is about to reach a protected branch;
- a person checks a range by hand, because a merge made with a server's button runs no hook.

A spec's state is read from its file **at the commit being checked**, never from a tracker: a hook
needs no network, and an old commit gets the same answer tomorrow. Standard library only.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentctl.errors import ApiError, ConfigError, NotFoundError, ValidationError
from agentctl.rules import DECLARATION_FILES, Rule

CONVENTIONAL = (
    "feat", "fix", "docs", "refactor", "test", "chore", "perf", "build", "ci", "style", "revert",
)  # fmt: skip
AUTOSQUASH = ("fixup! ", "squash! ", "amend! ")
INDEX = ""
"""The revision that stands for what is staged: `git show :path`."""

NEW = "new"
REMOVED = "removed"
"""The states of a spec with no file yet, and of one whose file is gone."""

_NONE = re.compile(r"none \(.{5,}\)")
_CHANGE = re.compile(r"(?P<id>\S+) (?P<old>\S.*?) -> (?P<new>\S.*)")
_SCISSORS = re.compile(r"^\S+ -{8,} >8 -{8,}$", re.M)
_PLACE = re.compile(r"\{(\w+)\}")
_ZEROS = re.compile(r"0+")


@dataclass(frozen=True)
class State:
    label: str
    done: bool


@dataclass(frozen=True)
class Kind:
    """One sort of spec: how its id looks, which file holds it, and where that file says its state.

    `file` is a path from the root that may hold `{id}`, `{group}` for a named group of `id`, and
    `*` within one folder. `state` is a regular expression with a `state` group, where `{id}`
    stands for the id: that is how the steps of one file each have a state.
    """

    name: str
    id: str
    file: str
    state: str
    done: frozenset[str]
    removed_is_done: bool = False
    ignore_case: bool = False
    """`P1` in a message is the file `p1-move.md`; such an id is written in capitals."""

    @property
    def _flags(self) -> re.RegexFlag:
        return re.M | re.I if self.ignore_case else re.M

    def _id(self, found: str) -> str:
        return found.upper() if self.ignore_case else found

    def shape(self) -> re.Pattern[str]:
        """The path of any file of this kind, whichever spec it is of."""
        anything = {place: "[^/]+" for place in _PLACE.findall(self.file)}
        return re.compile(_path_pattern(self.file, anything), self._flags)

    def path_pattern(self, spec: str) -> re.Pattern[str] | None:
        """What the path of ``spec``'s file looks like; ``None`` when it is not of this kind."""
        if not (match := re.fullmatch(self.id, spec)):
            return None
        known = {**{k: v or "" for k, v in match.groupdict().items()}, "id": spec}
        escaped = {key: re.escape(value) for key, value in known.items()}
        return re.compile(_path_pattern(self.file, escaped), self._flags)

    def ids_in(self, path: str, texts: Iterable[str]) -> set[str]:
        """The specs of this kind that a changed file may hold the state of."""
        if "{id}" in self.file:
            places = _PLACE.findall(self.file)
            values = {place: self.id if place == "id" else "[^/]+" for place in places}
            found = re.compile(_path_pattern(self.file, values, "id"), self._flags).fullmatch(path)
            return {self._id(found["id_"])} if found else set()
        if "{id}" not in self.state:
            return set()  # another name for a spec that is listed under its own kind
        listed = re.compile(self.state.replace("{id}", f"(?P<id_>{self.id})"), self._flags)
        ids = {self._id(match["id_"]) for text in texts for match in listed.finditer(text)}
        return {i for i in ids if (p := self.path_pattern(i)) and p.fullmatch(path)}

    def state_in(self, text: str, spec: str) -> State | None:
        found = re.search(self.state.replace("{id}", re.escape(spec)), text, self._flags)
        if not found:
            return None
        said = [found["state"], found.groupdict().get("category")]
        label = " ".join(found["state"].split())
        return State(label, any(" ".join(s.split()).lower() in self.done for s in said if s))


def _path_pattern(template: str, values: Mapping[str, str], capture: str | None = None) -> str:
    out, seen = [], False
    for index, part in enumerate(_PLACE.split(template)):
        if index % 2 == 0:
            out.append(re.escape(part).replace(r"\*", "[^/]*"))
        elif part != capture:
            out.append(values[part])
        else:
            out.append("(?P=id_)" if seen else f"(?P<id_>{values[part]})")
            seen = True
    return "".join(out)


@dataclass(frozen=True)
class Policy:
    """The `[commits]` table. `gate` is which paths wait for a spec that is done, if any do."""

    kinds: tuple[Kind, ...]
    protected: tuple[str, ...]
    types: tuple[str, ...] = CONVENTIONAL
    trailer: str = "Spec"
    state_trailer: str = "Spec-State"
    gate: Rule | None = None


def parse(text: str, source: str) -> Policy | None:
    """The policy a declaration holds; ``None`` when it has no `[commits]` table."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValidationError(f"{source} does not parse as TOML", detail=str(exc)) from exc
    table = data.get("commits")
    if table is None:
        return None
    at = f"{source} [commits]"
    _known(table, at, ("protected", "types", "trailer", "state_trailer", "done", "spec"))
    protected = _strings(table, "protected", at)
    if not protected:
        raise ValidationError(f"{at}: `protected` is missing", detail='such as ["main"]')
    entries = table.get("spec")
    if not isinstance(entries, list) or not entries:
        raise ValidationError(f"{at}: no kind of spec", detail="add one [[commits.spec]] for each")
    gate = None
    if "done" in table:
        _known(table["done"], f"{at} done", ("applies_to", "exempt"))
        gate = Rule(
            name="done",
            kind="process",
            rule="a spec is done before its work reaches a protected branch",
            applies_to=_strings(table["done"], "applies_to", at),
            exempt=_strings(table["done"], "exempt", at),
        )
    return Policy(
        kinds=tuple(_kind(entry, at) for entry in entries),
        protected=protected,
        types=_strings(table, "types", at) if "types" in table else CONVENTIONAL,
        trailer=_token(table, "trailer", "Spec", at),
        state_trailer=_token(table, "state_trailer", "Spec-State", at),
        gate=gate,
    )


def _known(table: object, at: str, keys: tuple[str, ...]) -> None:
    if not isinstance(table, dict):
        raise ValidationError(f"{at} must be a table")
    if unknown := sorted(set(table) - set(keys)):
        raise ValidationError(
            f"{at}: unknown key {', '.join(unknown)}", detail=f"one of: {', '.join(keys)}"
        )


def _strings(table: Mapping[str, Any], key: str, at: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValidationError(f"{at}: `{key}` must be a list of strings")
    return tuple(value)


def _token(table: Mapping[str, Any], key: str, default: str, at: str) -> str:
    value = table.get(key, default)
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", value):
        raise ValidationError(f"{at}: `{key}` must be letters, digits and hyphens")
    return value


def _kind(entry: object, at: str) -> Kind:
    where = f"{at} spec"
    _known(entry, where, ("name", "id", "file", "state", "done", "removed_is_done", "ignore_case"))
    assert isinstance(entry, dict)
    for key in ("name", "id", "file", "state"):
        if not isinstance(entry.get(key), str) or not entry[key]:
            raise ValidationError(f"{where}: `{key}` is missing, or is not text")
    where = f"{where} {entry['name']!r}"
    try:
        groups = set(re.compile(entry["id"]).groupindex)
        states = re.compile(entry["state"].replace("{id}", f"(?:{entry['id']})"), re.M).groupindex
    except re.error as exc:
        raise ValidationError(f"{where}: not a regular expression", detail=str(exc)) from exc
    if "state" not in states or groups & {"state", "category", "id", "id_"}:
        raise ValidationError(
            f"{where}: `state` needs a (?P<state>...) group, and `id` may not use that name",
            detail="nor `category`, `id` or `id_`",
        )
    if unknown := set(_PLACE.findall(entry["file"])) - groups - {"id"}:
        raise ValidationError(f"{where}: `file` names {sorted(unknown)}, no group of `id`")
    removed, ignore_case = entry.get("removed_is_done", False), entry.get("ignore_case", False)
    if not isinstance(removed, bool) or not isinstance(ignore_case, bool):
        raise ValidationError(f"{where}: `removed_is_done` and `ignore_case` are true or false")
    done = frozenset(" ".join(s.split()).lower() for s in _strings(entry, "done", where))
    if not done and not removed:
        raise ValidationError(f"{where}: `done` is missing", detail="the states that mean done")
    return Kind(
        entry["name"], entry["id"], entry["file"], entry["state"], done, removed, ignore_case
    )


class Repo:
    """The few git reads the rules need. A commit's files never change, so they are kept."""

    def __init__(self, path: Path) -> None:
        # The environment is git's own when a hook calls: GIT_INDEX_FILE is then what
        # `git commit -a` or `git commit <path>` is about to record, so it must stay.
        self.root = path
        self.root = Path(self.git("rev-parse", "--show-toplevel").strip())
        self._files: dict[str, list[str]] = {}

    def run(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["git", *args],
                cwd=self.root,
                input=stdin,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise NotFoundError(f"cannot run git in {self.root}", detail=str(exc)) from exc

    def git(self, *args: str, stdin: str | None = None) -> str:
        done = self.run(*args, stdin=stdin)
        if done.returncode:
            raise ApiError(f"git {args[0]} failed", detail=done.stderr.strip())
        return done.stdout

    def commit(self, rev: str) -> str | None:
        found = self.run("rev-parse", "-q", "--verify", f"{rev}^{{commit}}")
        return found.stdout.strip() if found.returncode == 0 else None

    def files(self, rev: str) -> list[str]:
        if rev not in self._files:
            args = ("ls-tree", "-r", "--name-only", "-z", rev) if rev else ("ls-files", "-z")
            self._files[rev] = [p for p in self.git(*args).split("\0") if p]
        return self._files[rev]

    def read(self, rev: str, path: str) -> str | None:
        shown = self.run("show", f"{rev}:{path}")
        return shown.stdout if shown.returncode == 0 else None

    def changed(self, old: str, new: str) -> list[str]:
        """Paths that differ. A rename is both of its paths, so that neither goes unseen."""
        ends = ("--cached", old) if new == INDEX else (old, new)
        listed = self.git("diff", "--name-only", "--no-renames", "-z", *ends)
        return [p for p in listed.split("\0") if p]

    def trailers(self, message: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        parsed = self.git("interpret-trailers", "--parse", "--no-divider", stdin=message)
        for line in parsed.splitlines():
            key, _, value = line.partition(":")
            found.setdefault(key.lower(), []).append(" ".join(value.split()))
        return found


def load(repo: Repo, rev: str) -> Policy:
    """The policy at ``rev``, or the one in the working tree for a commit older than it."""
    for name in DECLARATION_FILES:
        text = repo.read(rev, name)
        if text is not None and (policy := parse(text, name)):
            return policy
    for name in DECLARATION_FILES:
        if (repo.root / name).is_file():
            text = (repo.root / name).read_text(encoding="utf-8")
            if policy := parse(text, name):
                return policy
    raise ConfigError(
        "this repository declares no rule for its commits",
        detail=f"add a [commits] table to {DECLARATION_FILES[0]}",
    )


def spec_state(repo: Repo, policy: Policy, rev: str, spec: str) -> State | None:
    """The state of ``spec`` at ``rev``; ``None`` when no file there declares one."""
    for kind in policy.kinds:
        if not (pattern := kind.path_pattern(spec)):
            continue
        states = {}
        for path in repo.files(rev):
            if not pattern.fullmatch(path) or (text := repo.read(rev, path)) is None:
                continue
            if state := kind.state_in(text, spec):
                states[path] = state
        if len(states) > 1:
            raise ValidationError(f"spec {spec} has two files", detail=", ".join(states))
        if states:
            return next(iter(states.values()))
    return None


def state_changes(repo: Repo, policy: Policy, old: str, new: str) -> list[str]:
    """`<id> <old> -> <new>` for each spec whose state differs between two trees."""
    ids: set[str] = set()
    for path in repo.changed(old, new):
        # Asked of the path first: reading every changed file would read whole histories.
        texts: list[str] | None = None
        for kind in policy.kinds:
            if "{id}" not in kind.file and "{id}" in kind.state:
                if not kind.shape().fullmatch(path):
                    continue
                if texts is None:
                    texts = [t for rev in (old, new) if (t := repo.read(rev, path)) is not None]
            ids |= kind.ids_in(path, texts or ())
    changes = []
    for spec in sorted(ids):
        before, after = (spec_state(repo, policy, rev, spec) for rev in (old, new))
        was, now = before.label if before else NEW, after.label if after else REMOVED
        if (before or after) and was != now:
            changes.append(f"{spec} {was} -> {now}")
    return changes


def _subject_problem(policy: Policy, subject: str) -> str | None:
    if subject.startswith(AUTOSQUASH):
        return "still to be squashed: `git rebase --autosquash`"
    types = "|".join(map(re.escape, policy.types))
    if not policy.types or re.fullmatch(rf"(?:{types})(?:\([^()\s][^()]*\))?!?: \S.*", subject):
        return None
    return f"the subject must read `type(area): what changes`; types: {', '.join(policy.types)}"


def _message_problems(
    repo: Repo, policy: Policy, message: str, revs: tuple[str, ...]
) -> tuple[list[str], list[str], list[str]]:
    """What is wrong with a message by itself, then the specs and the state changes it names.

    A spec counts when any of ``revs`` has it: the commit that deletes a spec still names it.
    """
    problems = []
    if subject := _subject_problem(policy, message.split("\n", 1)[0]):
        problems.append(subject)
    trailers = repo.trailers(message)
    specs = trailers.get(policy.trailer.lower(), [])
    declared = trailers.get(policy.state_trailer.lower(), [])
    for key, values in ((policy.trailer, specs), (policy.state_trailer, declared)):
        if not values and re.search(rf"^{re.escape(key)}:", message, re.M | re.I):
            problems.append(
                f"git does not read the `{key}:` line as a trailer: the last paragraph must hold "
                "only `Key: value` lines, with no blank line between them"
            )
        elif not values and key == policy.trailer:
            problems.append(f"add `{key}: <id>`, or `{key}: none (<reason>)`, as the last line")
    for spec in specs:
        if not _NONE.fullmatch(spec) and not any(spec_state(repo, policy, r, spec) for r in revs):
            problems.append(f"`{policy.trailer}: {spec}`: no such spec, or its file says no state")
    for line in declared:
        if not _CHANGE.fullmatch(line):
            problems.append(f"`{policy.state_trailer}: {line}` must read `<id> <old> -> <new>`")
    return problems, specs, declared


def check_message(repo: Repo, text: str) -> list[str]:
    """The commit-msg hook: one message against what is staged.

    A merge and an autosquash pass. The hook cannot tell `--amend` from a new commit, so it
    accepts the state lines that fit either; :func:`check_range` then knows, and is exact.
    """
    if cut := _SCISSORS.search(text):
        text = text[: cut.start()]
    message = repo.git("stripspace", "--strip-comments", stdin=text)
    if not message or message.startswith(AUTOSQUASH) or repo.commit("MERGE_HEAD"):
        return []  # git itself refuses an empty message
    policy = load(repo, INDEX)
    head = repo.commit("HEAD")
    problems, _, declared = _message_problems(
        repo, policy, message, (INDEX, head) if head else (INDEX,)
    )
    if head:
        missing = [c for c in state_changes(repo, policy, head, INDEX) if c not in declared]
        before = repo.commit("HEAD^") if missing else None
        amended = before and set(state_changes(repo, policy, before, INDEX)) <= set(declared)
        if not amended:
            problems += [_undeclared(policy, change) for change in missing]
    return problems


def _undeclared(policy: Policy, change: str) -> str:
    return f"a spec changes state: add `{policy.state_trailer}: {change}`"


@dataclass(frozen=True)
class Report:
    """What was looked at, and what stops it. A count of zero is not a pass, so it is said."""

    commits: int
    problems: tuple[str, ...]


def check_range(repo: Repo, base: str | None, tip: str) -> Report:
    """What stops ``base..tip`` from reaching a protected branch; without a base, only ``tip``."""
    for rev in (base, tip):
        if rev is not None and not repo.commit(rev):
            raise NotFoundError(
                f"no commit {rev} here", detail="run `git fetch`, or check the name"
            )
    policy = load(repo, tip)
    span = [f"{base}..{tip}"] if base else ["-1", tip]
    commits = repo.git("rev-list", "--reverse", "--no-merges", *span, "--").split()
    problems: list[str] = []
    for commit in commits:
        message = repo.git("show", "-s", "--format=%B", commit)
        parent = repo.commit(f"{commit}^")
        found, specs, declared = _message_problems(
            repo, policy, message, (commit, parent) if parent else (commit,)
        )
        if parent:  # a first commit brings its specs with it: nothing changed state
            changes = state_changes(repo, policy, parent, commit)
            found += [_undeclared(policy, c) for c in changes if c not in declared]
            found += [
                f"`{policy.state_trailer}: {line}`: this commit does not make that change"
                for line in declared
                if _CHANGE.fullmatch(line) and line not in changes
            ]
        paths = repo.changed(parent, commit) if parent else repo.files(commit)
        if policy.gate and any(policy.gate.governs(path) for path in paths):
            found += [p for spec in specs if (p := _not_done(repo, policy, commit, tip, spec))]
        problems += [f"{commit[:8]}: {problem}" for problem in found]
    return Report(len(commits), tuple(problems))


def _not_done(repo: Repo, policy: Policy, commit: str, tip: str, spec: str) -> str | None:
    """Why the work of ``spec`` waits. Its state is the one at the tip, where it will land."""
    if _NONE.fullmatch(spec):
        return None
    if state := spec_state(repo, policy, tip, spec):
        return None if state.done else f"spec {spec} is `{state.label}`, not done"
    kinds = [kind for kind in policy.kinds if kind.path_pattern(spec)]
    if not kinds or any(kind.removed_is_done for kind in kinds):
        return None  # an id of no kind was already refused as "no such spec"
    return f"spec {spec} has no state at {tip[:12]}, so it is not known to be done"


def check_push(repo: Repo, lines: Iterable[str]) -> tuple[list[str], list[str]]:
    """The pre-push hook, from the lines git gives it: what to say, and what blocks the push."""
    notes: list[str] = []
    problems: list[str] = []
    for line in lines:
        fields = line.split()
        if len(fields) != 4:
            if fields:
                raise ValidationError("pre-push expects git's four fields a line", detail=line)
            continue
        _, tip, ref, base = fields
        branch = ref.removeprefix("refs/heads/")
        if _ZEROS.fullmatch(tip) or branch == ref:
            continue  # a branch being deleted, or a tag
        if branch not in load(repo, tip).protected:
            continue
        new = bool(_ZEROS.fullmatch(base))
        report = check_range(repo, None if new else base, tip)
        what = "only its last commit: the branch is new there" if new else f"{report.commits}"
        notes.append(f"{branch}: commits checked: {what}")
        problems += report.problems
    return notes, problems


def specs(repo: Repo, rev: str) -> dict[str, dict[str, State]]:
    """Every spec each kind finds at ``rev``. A kind that finds none has a pattern to fix."""
    policy = load(repo, rev)
    found: dict[str, dict[str, State]] = {}
    for kind in policy.kinds:
        rows = found.setdefault(kind.name, {})
        shape = kind.shape()
        for path in repo.files(rev):
            if not shape.fullmatch(path) or (text := repo.read(rev, path)) is None:
                continue
            for spec in sorted(kind.ids_in(path, (text,))):
                if state := kind.state_in(text, spec):
                    rows[spec] = state
    return found


HOOKS = {
    "commit-msg": """#!/bin/sh
# Each commit names its spec: the [commits] table of .agent-rules.toml says how.
# AGENTCTL may hold another way to run it, such as `uvx --from <folder> agentctl`.
exec ${AGENTCTL:-agentctl} commits message "$1" >&2
""",
    "pre-push": """#!/bin/sh
# What reaches a protected branch names its spec: the [commits] table of .agent-rules.toml.
# AGENTCTL may hold another way to run it, such as `uvx --from <folder> agentctl`.
exec ${AGENTCTL:-agentctl} commits pre-push >&2
""",
}

JOIN = {
    "commit-msg": '${AGENTCTL:-agentctl} commits message "$1" >&2 || exit 1',
    "pre-push": (
        "refs=$(cat)   # git gives the refs once: keep them for whoever else reads them\n"
        "printf '%s\\n' \"$refs\" | ${AGENTCTL:-agentctl} commits pre-push >&2 || exit 1"
    ),
}
"""The lines for a hook that already exists, near its top."""


def install(repo: Repo) -> dict[str, str]:
    """Write each hook where there is none. One that exists is somebody's gate: it is not touched.

    Returns `written`, `present` (it already calls this) or `kept` for each hook.
    """
    load(repo, INDEX)  # a hook with no rule to check would block every commit
    folder = repo.root / repo.git("rev-parse", "--git-path", "hooks").strip()
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, body in HOOKS.items():
        path = folder / name
        if path.exists() or path.is_symlink():
            text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
            call = "commits message" if name == "commit-msg" else "commits pre-push"
            result[name] = "present" if call in text else "kept"
            continue
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
        result[name] = "written"
    return result
