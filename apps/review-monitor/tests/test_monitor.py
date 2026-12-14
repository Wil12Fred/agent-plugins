"""The review monitor's rules, one test each. GitLab and Slack are fakes: nothing here
reaches a network."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import ApiError, AuthenticationError, NotFoundError, ValidationError

from review_monitor import monitor

ME = "reviewer"
SLACK_ME = "U_ME"
ROOT_TS = "1712345678.000100"
HOST = "gitlab.example.com"
URL = f"https://{HOST}/team/widget/-/merge_requests/351"
PERMALINK = "https://example.slack.com/archives/D0A1/p1712345678000100"
LABEL = "PROJ-122 widget!351"


def _mr(**overrides: Any) -> dict[str, Any]:
    mr = {
        "state": "opened",
        "sha": "a" * 40,
        "changes_count": "3",
        "reviewers": [{"username": ME}],
        "assignees": [{"username": "author"}],
        "web_url": URL,
    }
    mr.update(overrides)
    return mr


class FakeSources:
    """Canned GitLab/Slack answers; ``fail`` raises on the next N merge_request calls."""

    def __init__(
        self,
        *,
        mr: dict[str, Any] | None = None,
        approved_by: list[str] | None = None,
        notes: list[dict[str, Any]] | None = None,
        thread: list[dict[str, Any]] | None = None,
        history: list[dict[str, Any]] | None = None,
        threads: dict[str, list[dict[str, Any]]] | None = None,
        fail: int = 0,
    ) -> None:
        self.history_ = history or []
        self.threads = threads or {}
        self.read: list[str] = []
        self.mr = mr or _mr()
        self.approved_by = approved_by or []
        self.notes_ = notes or []
        self.thread_ = thread or [{"ts": ROOT_TS, "user": "U_AUTHOR", "text": "review pls"}]
        self.fail = fail

    def merge_request(self, project: str, iid: int) -> dict[str, Any]:
        if self.fail:
            self.fail -= 1
            raise ApiError("could not read team/widget!351: no answer")
        return copy.deepcopy(self.mr)

    def approvals(self, project: str, iid: int) -> dict[str, Any]:
        return {"approved_by": [{"user": {"username": u}} for u in self.approved_by]}

    def notes(self, project: str, iid: int) -> list[dict[str, Any]]:
        return copy.deepcopy(self.notes_)

    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]:
        self.read.append(ts)
        return copy.deepcopy(self.threads.get(ts, self.thread_ if ts == ROOT_TS else []))

    def history(self, channel: str, since: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self.history_)


def _said(poll: monitor.Poll) -> list[str]:
    return [str(e) for e in poll.events]


def _note(id_: int, author: str, body: str = "hi", *, system: bool = False) -> dict[str, Any]:
    return {"id": id_, "author": {"username": author}, "body": body, "system": system}


WATCH = monitor.Watch(
    project="team/widget",
    iid=351,
    ticket="PROJ-122",
    channel="D0A1",
    thread_ts=ROOT_TS,
    me=ME,
    slack_me=frozenset({SLACK_ME, "B_ME"}),
)


def _run(
    sources: FakeSources, tmp_path: Path, *, polls: list[Any] | None = None
) -> tuple[int, list[str], list[str]]:
    """Run the loop; ``polls`` is a list of callables mutating ``sources`` between polls."""
    emitted: list[str] = []
    logged: list[str] = []
    steps = list(polls or [])

    def sleep(_: float) -> None:
        if steps:
            steps.pop(0)(sources)
        else:
            raise AssertionError("the monitor did not stop when the review was over")

    code, _ = monitor.run(
        WATCH,
        sources,
        state_path=tmp_path / "state.json",
        interval=0,
        emit=lambda _poll, text: emitted.append(text),
        log=logged.append,
        sleep=sleep,
    )
    return code, emitted, logged


# --- rule 4: it exits by itself when the review is over -------------------------
@pytest.mark.parametrize("state", ["merged", "closed"])
def test_rule_merged_or_closed_mr_exits_zero(state: str, tmp_path: Path) -> None:
    """Rule 4: a merged or closed MR ends the watch with exit 0 and one line."""
    code, emitted, _ = _run(FakeSources(mr=_mr(state=state)), tmp_path)
    assert code == 0
    assert emitted == [f"[{LABEL}] MR is {state} — monitor done."]


def test_rule_approved_by_us_exits_zero(tmp_path: Path) -> None:
    """Rule 4: our username in approved_by ends the watch, before any activity is read."""
    sources = FakeSources(approved_by=["other", ME], notes=[_note(1, "author")])
    code, emitted, _ = _run(sources, tmp_path)
    assert code == 0
    assert emitted == [f"[{LABEL}] approved by {ME} — monitor done."]


def test_rule_approval_by_someone_else_does_not_end_the_watch() -> None:
    """Rule 4, control: only OUR approval is terminal; another reviewer's keeps us watching."""
    poll = monitor.poll_once(WATCH, {}, FakeSources(approved_by=["other"]))
    assert poll.terminal is None


def test_rule_no_longer_reviewer_nor_assignee_exits_zero(tmp_path: Path) -> None:
    """Rule 4: reassigned away (not reviewer, not assignee) ends the watch."""
    sources = FakeSources()
    code, emitted, _ = _run(
        sources,
        tmp_path,
        polls=[lambda s: setattr(s, "mr", _mr(reviewers=[{"username": "other"}], assignees=[]))],
    )
    assert code == 0
    assert emitted == [f"[{LABEL}] {ME} is no longer a reviewer (now: other) — monitor done."]


def test_rule_being_the_assignee_still_counts_as_ours() -> None:
    """Rule 4, control: assignee without reviewer is still our review."""
    mr = _mr(reviewers=[], assignees=[{"username": ME}])
    assert monitor.poll_once(WATCH, {}, FakeSources(mr=mr)).terminal is None


def test_rule_sustained_outage_emits_and_exits_one(tmp_path: Path) -> None:
    """Silence never means "broken": 10 failed polls in a row emit one line and exit 1."""
    sources = FakeSources(fail=monitor.MAX_CONSECUTIVE_FAILURES)
    code, emitted, logged = _run(
        sources, tmp_path, polls=[lambda s: None] * (monitor.MAX_CONSECUTIVE_FAILURES - 1)
    )
    assert code == 1
    assert len(emitted) == 1
    assert emitted[0].startswith(f"[{LABEL}] monitor stopping — 10 consecutive")
    assert sum("poll failed" in line for line in logged) == 10


def test_rule_a_blip_is_retried_silently(tmp_path: Path) -> None:
    """Control for the outage: a transient failure is logged and retried; nothing on stdout."""
    sources = FakeSources(fail=2)
    code, emitted, logged = _run(
        sources,
        tmp_path,
        polls=[lambda s: None, lambda s: None, lambda s: setattr(s, "mr", _mr(state="merged"))],
    )
    assert code == 0
    assert emitted == [f"[{LABEL}] MR is merged — monitor done."]
    assert sum("poll failed" in line for line in logged) == 2


# --- rule 3: what counts as "your turn" ------------------------------------------
def test_rule_system_notes_are_ignored() -> None:
    """Your turn: GitLab's own system notes (pushes, labels) are never "they answered"."""
    sources = FakeSources(notes=[_note(1, "author", "added 1 commit", system=True)])
    assert _said(monitor.poll_once(WATCH, {}, sources)) == []


def test_rule_our_own_notes_and_replies_are_ignored() -> None:
    """Your turn: our own MR note and our own Slack reply are not the ball coming back."""
    sources = FakeSources(
        notes=[_note(1, ME, "my review")],
        thread=[
            {"ts": ROOT_TS, "user": "U_AUTHOR", "text": "review pls"},
            {"ts": "1712345700.000100", "user": SLACK_ME, "text": "on it"},
        ],
    )
    assert _said(monitor.poll_once(WATCH, {}, sources)) == []


def test_rule_a_note_by_someone_else_is_our_turn() -> None:
    """Your turn, control: a non-system note by anyone but us emits, its body flattened."""
    sources = FakeSources(notes=[_note(7, "author", "fixed\n\nplease  re-check")])
    poll = monitor.poll_once(WATCH, {}, sources)
    assert _said(poll) == ["MR comment by @author: fixed please re-check"]
    assert poll.lines(WATCH.label).splitlines() == [
        f"[{LABEL}] your turn — 1 new:",
        "  • MR comment by @author: fixed please re-check",
        f"  {URL}",
    ]


def test_rule_head_sha_move_emits() -> None:
    """Your turn: the head sha moved — what we reviewed is not on the branch any more."""
    state: dict[str, Any] = {"sha": "b" * 40, "note_ids": [], "slack_ts": [ROOT_TS]}
    poll = monitor.poll_once(WATCH, state, FakeSources())
    assert _said(poll) == [
        "new commits: bbbbbbbb -> aaaaaaaa (3 files) — the branch moved under the review"
    ]
    assert poll.state["sha"] == "a" * 40
    assert state["sha"] == "b" * 40  # the caller's state is not touched


def test_rule_first_sha_seen_is_not_a_move() -> None:
    """Your turn, control: with no recorded sha there is nothing to compare, so no event."""
    assert _said(monitor.poll_once(WATCH, {}, FakeSources())) == []


def test_rule_a_slack_reply_by_someone_else_is_our_turn_but_the_request_is_not() -> None:
    """Your turn: a new reply by someone else emits; the original request never does."""
    sources = FakeSources(
        thread=[
            {"ts": ROOT_TS, "user": "U_AUTHOR", "text": "review pls"},
            {"ts": "1712345800.000200", "user": "U_AUTHOR", "text": "pushed the fix"},
        ]
    )
    assert _said(monitor.poll_once(WATCH, {}, sources)) == [
        "Slack reply from U_AUTHOR: pushed the fix"
    ]


def test_rule_pending_is_said_once_then_silent(tmp_path: Path) -> None:
    """Rule 3: what is already ours goes out once at start; an unchanged poll is silent."""
    sources = FakeSources(notes=[_note(1, "author", "answered")])
    code, emitted, logged = _run(
        sources,
        tmp_path,
        polls=[lambda s: None, lambda s: setattr(s, "mr", _mr(state="merged"))],
    )
    assert code == 0
    assert len(emitted) == 2  # the pending note once, then the terminal line
    assert "MR comment by @author: answered" in emitted[0]
    assert emitted[1].endswith("MR is merged — monitor done.")
    assert logged.count(f"{LABEL}: armed as reviewer at aaaaaaaa, holding") == 1


def test_rule_state_survives_a_restart(tmp_path: Path) -> None:
    """Rule 3: a restarted monitor reads the same state file and re-emits nothing."""
    path = tmp_path / "state.json"
    sources = FakeSources(notes=[_note(1, "author")])
    first = monitor.poll_once(WATCH, {}, sources)
    assert first.events  # control: the first pass speaks
    monitor.save_state(path, first.state)
    reloaded = monitor.load_state(path, WATCH.anchor)
    assert json.loads(path.read_text())["note_ids"] == [1]
    assert _said(monitor.poll_once(WATCH, reloaded, sources)) == []


# --- rules 1 and 2: the thread anchors it, and the targets come out of it --------
def test_rule_mr_url_and_ticket_are_resolved_from_the_thread() -> None:
    """Rule 2: MR URL and ticket key are read from the thread, follow-ups included."""
    messages = [{"text": f"review pls {URL}"}, {"text": "it is PROJ-122"}]
    assert monitor.resolve_targets(messages, host=HOST) == ("team/widget", 351, "PROJ-122")


def test_rule_a_word_before_a_bang_is_not_a_project() -> None:
    """Rule 2: ``repo !351`` is ambiguous prose. Failure seen in review: with a group set,
    "please review !351" resolved ``team/review!351`` and watched an MR nobody named."""
    for text in ("please review !351", "look at !351", "widget !351", "widget\n!351"):
        assert monitor.resolve_targets([{"text": text}], host=HOST)[:2] == (None, None), text
        # with the project given, the number is that project's, whatever word precedes it
        found = monitor.resolve_targets([{"text": text}], host=HOST, project="team/widget")
        assert found[:2] == ("team/widget", 351), text


def test_rule_a_project_path_before_a_bang_resolves_on_its_line() -> None:
    """Rule 2, control: ``group/repo !351`` names a project, without any option; the path
    and the number must share a line."""
    found = monitor.resolve_targets([{"text": "see team/widget !351 PROJ-9"}], host=HOST)
    assert found == ("team/widget", 351, "PROJ-9")
    assert monitor.resolve_targets([{"text": "team/widget\n!351"}], host=HOST)[:2] == (None, None)


def test_rule_with_project_a_bang_resolves_and_the_named_repo_wins() -> None:
    """Rule 2: ``--project`` makes ``!351`` mean that project's MR. A bang after this repo's
    name beats one after any other word; a bang after another project's path is never it."""
    project = "team/widget"
    assert monitor.resolve_targets([{"text": "!351 please"}], host=HOST, project=project)[:2] == (
        project,
        351,
    )
    text = [{"text": "after deploy !148 and other !200, review widget !351"}]
    assert monitor.resolve_targets(text, host=HOST, project=project)[:2] == (project, 351)
    other = [{"text": "team/other !200"}]
    assert monitor.resolve_targets(other, host=HOST, project=project)[:2] == (None, None)
    same = [{"text": "!148, then team/widget !351"}]
    assert monitor.resolve_targets(same, host=HOST, project=project)[:2] == (project, 351)


def test_rule_an_explicit_url_beats_a_bang() -> None:
    """Rule 2: an explicit URL wins over ``team/other !531`` in the same thread."""
    messages = [{"text": "team/other !531"}, {"text": URL}]
    assert monitor.resolve_targets(messages, host=HOST)[:2] == ("team/widget", 351)


def test_rule_hosts_compare_without_case_or_the_default_port() -> None:
    """``GitLab.Example.com:443`` and ``gitlab.example.com`` are one host; comparing them as
    text refused a valid link."""
    loud = "https://GitLab.Example.com:443/team/widget/-/merge_requests/351"
    assert monitor.resolve_targets([{"text": loud}], host=HOST)[:2] == ("team/widget", 351)
    assert monitor.parse_mr_url(loud, HOST) == ("team/widget", 351)
    with pytest.raises(ValidationError):  # control: another port is another host
        monitor.parse_mr_url("https://gitlab.example.com:8443/a/b/-/merge_requests/1", HOST)


def test_rule_an_mr_on_another_host_is_refused_not_watched_here() -> None:
    """Refuse rather than guess: a link to another GitLab would be watched on the wrong one."""
    with pytest.raises(ValidationError, match="GITLAB_HOST"):
        monitor.resolve_targets([{"text": URL}], host="gitlab.other.example")
    with pytest.raises(ValidationError, match="GITLAB_HOST"):
        monitor.parse_mr_url(URL, "gitlab.other.example")
    assert monitor.parse_mr_url(URL, HOST) == ("team/widget", 351)


def test_rule_things_that_are_not_ticket_keys() -> None:
    """Rule 2: ``us-east-1``, ``UTF-8`` and the number in an MR URL are not ticket keys."""
    assert monitor.first_ticket("on us-east-1, in UTF-8, per RFC-9110") is None
    assert monitor.resolve_targets([{"text": f"{URL} on us-east-1"}], host=HOST)[2] is None
    assert monitor.first_ticket("UTF-8 and then OPS-42") == "OPS-42"


def test_rule_no_slack_permalink_refuses() -> None:
    """Rule 1: without a Slack message permalink there is nothing to anchor to."""
    with pytest.raises(ValidationError):
        monitor.parse_permalink(URL)
    assert monitor.parse_permalink(PERMALINK) == ("D0A1", ROOT_TS)


def test_rule_a_reply_permalink_anchors_on_its_thread() -> None:
    """Rule 1: a permalink to a reply carries thread_ts; the thread is the anchor."""
    reply = "https://example.slack.com/archives/C0B2/p1712345900000300?thread_ts=1712345678.000100&cid=C0B2"
    assert monitor.parse_permalink(reply) == ("C0B2", ROOT_TS)


# --- state is committed only after a whole poll, and only after it was said -----
class Flaky(FakeSources):
    """Fails ``notes`` or ``thread`` on demand, after the MR itself was read."""

    fail_notes = False
    fail_thread = False

    def notes(self, project: str, iid: int) -> list[dict[str, Any]]:
        if self.fail_notes:
            raise ApiError("could not read notes: no answer")
        return super().notes(project, iid)

    def thread(self, channel: str, ts: str) -> list[dict[str, Any]]:
        if self.fail_thread:
            raise ApiError("conversations.replies: no answer")
        return super().thread(channel, ts)


def test_rule_a_poll_that_fails_halfway_marks_nothing_seen() -> None:
    """A failed poll leaves the state as it was. Failure seen in review: the sha was recorded
    before the notes call failed, so the retry saw no move and "new commits" was never said;
    the same for a note recorded before the Slack call failed."""
    sources = Flaky()
    state = monitor.poll_once(WATCH, {}, sources).state
    sources.mr = _mr(sha="b" * 40)
    sources.fail_notes = True
    with pytest.raises(ApiError):
        monitor.poll_once(WATCH, state, sources)
    sources.fail_notes = False
    moved = monitor.poll_once(WATCH, state, sources)
    assert [e for e in _said(moved) if e.startswith("new commits")]

    sources.notes_ = [_note(9, "author", "please fix")]
    sources.fail_thread = True
    with pytest.raises(ApiError):
        monitor.poll_once(WATCH, moved.state, sources)
    sources.fail_thread = False
    assert _said(monitor.poll_once(WATCH, moved.state, sources)) == [
        "MR comment by @author: please fix"
    ]


def test_rule_an_event_that_could_not_be_said_is_not_saved_as_seen(tmp_path: Path) -> None:
    """Emit first, then save: a broken stdout (the reader went away) must not leave the
    event marked seen on disk, or the restarted monitor never says it."""
    sources = FakeSources(notes=[_note(1, "author", "answered")])
    path = tmp_path / "state.json"

    def broken(_poll: monitor.Poll | None, _text: str) -> None:
        raise BrokenPipeError

    with pytest.raises(BrokenPipeError):
        monitor.run(WATCH, sources, state_path=path, interval=0, emit=broken, log=lambda _: None)
    assert monitor.load_state(path, WATCH.anchor).get("note_ids", []) == []
    # control: the same poll with a working stdout records the note
    emitted: list[str] = []
    sources.mr = _mr()
    calls = iter([lambda: setattr(sources, "mr", _mr(state="merged"))])
    monitor.run(
        WATCH,
        sources,
        state_path=path,
        interval=0,
        emit=lambda _p, t: emitted.append(t),
        log=lambda _: None,
        sleep=lambda _: next(calls)(),
    )
    assert monitor.load_state(path, WATCH.anchor)["note_ids"] == [1]


def test_rule_state_is_written_whole_or_not_at_all(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A crash mid-write must not leave a truncated file: write a temporary file, then
    replace. If the replace never happens, the previous state is still there."""
    path = tmp_path / "state.json"
    monitor.save_state(path, {"note_ids": [1]})

    def no_replace(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(monitor.os, "replace", no_replace)
    with pytest.raises(OSError):
        monitor.save_state(path, {"note_ids": [1, 2]})
    assert monitor.load_state(path, WATCH.anchor) == {"note_ids": [1]}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json"]


# --- a permanent failure stops at once; a strange answer is an outage, not a crash
class Broken(FakeSources):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error
        self.calls = 0

    def merge_request(self, project: str, iid: int) -> dict[str, Any]:
        self.calls += 1
        raise self.error


@pytest.mark.parametrize(
    "error",
    [
        NotFoundError("could not read team/widget!351: HTTP 404"),
        AuthenticationError("conversations.replies: missing_scope"),
        ValidationError("bad project"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_rule_a_permanent_failure_stops_at_once(error: Exception, tmp_path: Path) -> None:
    """A 404, a rejected token or a missing scope will not heal by waiting: retrying them ten
    times only delays the answer by ten intervals. One event, then the error itself."""
    sources = Broken(error)
    emitted: list[str] = []
    with pytest.raises(type(error)):
        monitor.run(
            WATCH,
            sources,
            state_path=tmp_path / "s.json",
            interval=0,
            emit=lambda _p, t: emitted.append(t),
            log=lambda _: None,
            sleep=lambda _: None,
        )
    assert sources.calls == 1
    assert len(emitted) == 1 and "monitor stopping" in emitted[0]


def test_rule_an_answer_of_the_wrong_shape_is_an_outage_not_a_crash(tmp_path: Path) -> None:
    """GitLab answering an object without ``sha`` raised KeyError out of the loop: a
    traceback and no event. It counts as a failed poll, and ten of them are an outage."""
    sources = FakeSources(mr={"state": "opened", "reviewers": [{"username": ME}]})
    code, emitted, logged = _run(
        sources, tmp_path, polls=[lambda s: None] * (monitor.MAX_CONSECUTIVE_FAILURES - 1)
    )
    assert code == 1
    assert len(emitted) == 1 and "consecutive poll failures" in emitted[0]
    assert "unexpected answer" in logged[0]


# --- never assigned is not "no longer"; our own bot is not someone else ----------
def test_rule_never_assigned_is_watched_until_approval_or_merge(tmp_path: Path) -> None:
    """Rule 4 reads "no longer": a review asked for in Slack without adding you in GitLab
    ("just approve, no need to assign yourself") ended on its first poll as "no longer a
    reviewer". Never assigned, it is watched until your approval, a merge or a close."""
    sources = FakeSources(mr=_mr(reviewers=[{"username": "other"}], assignees=[]))
    poll = monitor.poll_once(WATCH, {}, sources)
    assert poll.terminal is None and not poll.state.get("was_assigned")
    code, emitted, logged = _run(
        sources, tmp_path, polls=[lambda s: setattr(s, "approved_by", [ME])]
    )
    assert code == 0 and emitted[-1].endswith(f"approved by {ME} — monitor done.")
    assert any("neither reviewer nor assignee" in line for line in logged)


def test_rule_assigned_once_then_removed_still_ends_the_watch() -> None:
    """Rule 4, control: once seen as reviewer, being removed is terminal."""
    state = monitor.poll_once(WATCH, {}, FakeSources()).state
    assert state["was_assigned"] is True
    removed = FakeSources(mr=_mr(reviewers=[], assignees=[]))
    assert monitor.poll_once(WATCH, state, removed).terminal == "unassigned"


def test_rule_our_bot_is_us_and_another_bot_is_named() -> None:
    """Your turn: a post by our own bot (``bot_id``, no ``user``) is not the ball coming back;
    another bot's is reported by its name. Failure seen in review: "Slack reply from None"."""
    sources = FakeSources(
        thread=[
            {"ts": ROOT_TS, "user": "U_AUTHOR", "text": "review pls"},
            {"ts": "1712345900.1", "bot_id": "B_ME", "subtype": "bot_message", "text": "mine"},
            {"ts": "1712345901.1", "bot_id": "B_CI", "username": "ci", "text": "pipeline red"},
            {"ts": "1712345902.1", "bot_id": "B_X", "text": "anonymous"},
        ]
    )
    assert _said(monitor.poll_once(WATCH, {}, sources)) == [
        "Slack reply from ci: pipeline red",
        "Slack reply from bot B_X: anonymous",
    ]


def test_rule_gitlabs_short_reference_resolves_with_project() -> None:
    """Rule 2: ``widget!351`` with no space is GitLab's own short reference. Failure seen in
    review: the lookbehind meant for a bare ``!351`` also rejected the ``!`` right after the
    repo word, so the reference resolved nothing even with ``--project``."""
    project = "team/widget"
    for text in (
        "please look at widget!351",
        "fixed in widget!351, thanks",
        "see other/thing!4 and widget!351",
    ):
        found = monitor.resolve_targets([{"text": text}], host=HOST, project=project)
        assert found[:2] == (project, 351), text
    # control: without --project a word before the bang is still not a project
    assert monitor.resolve_targets([{"text": "please review !351"}], host=HOST)[:2] == (
        None,
        None,
    )


# --- the state file is the caller's ----------------------------------------------
def _watch_once(sources: FakeSources, path: Path | None) -> list[str]:
    """One run: a poll with the review open, then a merge that ends it."""
    said: list[str] = []
    monitor.run(
        WATCH,
        sources,
        state_path=path,
        interval=0,
        emit=lambda _, text: said.append(text),
        log=lambda _: None,
        sleep=lambda _: setattr(sources, "mr", _mr(state="merged")),
    )
    return said[:-1]  # the last one is the merge


def test_rule_nothing_is_written_without_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: no argument, no file, anywhere; it used to keep one under the cache directory."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    monkeypatch.chdir(home)
    notes = [_note(1, "author", "please look")]
    assert len(_watch_once(FakeSources(notes=notes), None)) == 1
    assert list(home.iterdir()) == []
    assert len(_watch_once(FakeSources(notes=notes), None)) == 1  # so a later run repeats it

    path = home / "spec" / "review.json"  # control: named, it is written and picked up
    assert len(_watch_once(FakeSources(notes=notes), path)) == 1
    assert json.loads(path.read_text())["review"] == WATCH.anchor
    assert _watch_once(FakeSources(notes=notes), path) == []


@pytest.mark.parametrize("text", ["# A spec\n", "[1, 2]", '{"title": "mine"}', "{half"])
def test_rule_a_file_with_something_else_is_refused_and_left(text: str, tmp_path: Path) -> None:
    """Rule: a mistyped path must not cost somebody their document."""
    path = tmp_path / "README.md"
    path.write_text(text)
    with pytest.raises(ValidationError, match="left as it is"):
        _watch_once(FakeSources(), path)
    assert path.read_text() == text


def test_rule_one_file_is_one_review(tmp_path: Path) -> None:
    """Rule: another review's state would pass this one's comments off as already said."""
    path = tmp_path / "state.json"
    monitor.save_state(path, {"review": "team/other!9@C1-1.1", "note_ids": [1]})
    with pytest.raises(ValidationError, match="team/other!9"):
        _watch_once(FakeSources(), path)
    path.write_text("")  # control: an empty file is one to start in
    assert monitor.load_state(path, WATCH.anchor) == {}
    path.write_text('{"note_ids": [1], "sha": "a"}')  # and one from before it said whose
    assert monitor.load_state(path, WATCH.anchor)["note_ids"] == [1]


# --- the other side: a review you asked for --------------------------------------
MINE = _mr(author={"username": ME}, reviewers=[{"username": "other"}], assignees=[])


def test_rule_the_author_hears_approvals_and_goes_on_until_the_merge() -> None:
    """Rule 4: an approval ends a reviewer's watch and is the author's turn to merge. Before,
    the author heard nothing of it."""
    first = monitor.poll_once(WATCH, {}, FakeSources(mr=MINE))
    assert first.terminal is None and first.events == [] and first.state["role"] == "author"
    given = monitor.poll_once(WATCH, first.state, FakeSources(mr=MINE, approved_by=["other"]))
    assert given.terminal is None and _said(given) == ["approved by @other"]
    again = monitor.poll_once(WATCH, given.state, FakeSources(mr=MINE, approved_by=["other"]))
    assert again.events == []
    taken = monitor.poll_once(WATCH, again.state, FakeSources(mr=MINE))
    assert _said(taken) == ["@other's approval is gone"]
    assert monitor.poll_once(WATCH, {}, FakeSources(mr={**MINE, "state": "merged"})).terminal
    # control: a reviewer is not told that another reviewer approved
    assert monitor.poll_once(WATCH, {}, FakeSources(approved_by=["other"])).events == []


def test_rule_the_author_is_not_told_of_their_own_push_nor_dropped() -> None:
    """Rule 3: after fixing what was asked, the push is ours and would only wake us up. Rule 4:
    an author is on the review whoever is assigned."""
    state = monitor.poll_once(WATCH, {}, FakeSources(mr={**MINE, "assignees": [{"username": ME}]}))
    moved = monitor.poll_once(WATCH, state.state, FakeSources(mr={**MINE, "sha": "b" * 40}))
    assert moved.events == [] and moved.terminal is None
    self_approved = monitor.poll_once(WATCH, {}, FakeSources(mr=MINE, approved_by=[ME]))
    assert self_approved.terminal is None and self_approved.events == []


# --- the whole conversation -------------------------------------------------------
def _m(ts: str, user: str = "U_AUTHOR", text: str = "hi", **more: Any) -> dict[str, Any]:
    return {"ts": ts, "user": user, "text": text, **more}


ROOT = _m(ROOT_TS, text="review pls")
AT = replace(WATCH, workspace="https://example.slack.com")


def test_rule_what_is_written_outside_the_thread_is_told_and_left_to_judge() -> None:
    """People answer in the conversation as often as in the thread. Nothing here can know what a
    loose message is about, so it says where it was written and leaves the rest to its reader."""
    sources = FakeSources(
        thread=[ROOT, _m("1712345700.1", text="looking", thread_ts=ROOT_TS)],
        history=[
            _m("1712345900.1", text="lunch?", latest_reply="1712345950.1"),
            _m("1712345800.1", SLACK_ME, "mine"),
            _m("1712345790.1", text="", subtype="channel_join"),
            ROOT,
        ],
        threads={
            "1712345900.1": [
                _m("1712345900.1", text="lunch?", thread_ts="1712345900.1"),
                _m("1712345950.1", text="after your fix", thread_ts="1712345900.1"),
            ]
        },
    )
    poll = monitor.poll_once(AT, {}, sources)
    rows = [e.row() for e in poll.events]
    shape = [(r["text"], r["turn"], r["in_request_thread"], r["new_thread"]) for r in rows]
    assert shape == [
        ("looking", "yours", True, False),
        ("lunch?", "judge", False, True),
        ("after your fix", "judge", False, False),
    ]
    assert rows[1]["link"] == "https://example.slack.com/archives/D0A1/p17123459001"
    assert rows[2]["link"].endswith("/p17123459501?thread_ts=1712345900.1&cid=D0A1")
    assert "lunch? (https://example.slack.com/" in str(poll.events[1])

    sources.read.clear()
    again = monitor.poll_once(AT, poll.state, sources)
    assert again.events == []
    assert sources.read == [ROOT_TS]  # a thread with nothing new is not read again

    only = monitor.poll_once(replace(AT, only_thread=True), {}, sources)  # control
    assert [e.text for e in only.events] == ["looking"]


def test_rule_only_what_is_surely_yours_is_called_your_turn() -> None:
    loose = FakeSources(history=[_m("1712345900.1", text="lunch?")])
    assert monitor.poll_once(AT, {}, loose).lines(LABEL).startswith(f"[{LABEL}] is it yours? — 1")
    loose.notes_ = [_note(1, "author")]
    assert monitor.poll_once(AT, {}, loose).lines(LABEL).startswith(f"[{LABEL}] your turn — 2")


def test_rule_a_comment_says_where_it_is() -> None:
    [event] = monitor.poll_once(WATCH, {}, FakeSources(notes=[_note(7, "author")])).events
    assert event.row() == {
        "event": "gitlab_comment",
        "turn": "yours",
        "author": "author",
        "text": "hi",
        "link": f"{URL}#note_7",
        "note_id": 7,
    }
