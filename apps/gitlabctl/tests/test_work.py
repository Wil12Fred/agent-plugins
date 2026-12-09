"""`repos` and `reviews`: what they ask GitLab, and what they make of the answers."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from opscore.errors import (
    ApiError,
    AuthenticationError,
    ConfigError,
    NotFoundError,
    ValidationError,
)
from opscore.output import Output, set_output
from opscore.rest import Call
from typer.testing import CliRunner

from gitlabctl import cli, work


class Answers:
    """A fake fetch: answers by path, remembers each call and whether it paged."""

    def __init__(self, table: dict[str, Any]) -> None:
        self.table = table
        self.calls: list[tuple[Call, bool]] = []

    def __call__(self, made: Call, paginate: bool) -> Any:
        self.calls.append((made, paginate))
        found = self.table.get(made.path)
        if found is None:
            raise NotFoundError(f"no {made.path}")
        return found(made) if callable(found) else found


def project(pid: int, path: str, namespace: str = "team", archived: bool = False) -> dict[str, Any]:
    return {
        "id": pid,
        "path": path,
        "name": path.title(),
        "path_with_namespace": f"{namespace}/{path}",
        "archived": archived,
        "default_branch": "main",
        "ssh_url_to_repo": f"git@gitlab.example.com:{namespace}/{path}.git",
        "web_url": f"https://gitlab.example.com/{namespace}/{path}",
    }


# --- repos ------------------------------------------------------------------
def test_rule_repos_lists_a_group_with_its_subgroups_paged(tmp_path: Path) -> None:
    fetch = Answers({"/api/v4/groups/team%2Fsub/projects": [project(1, "api", "team/sub")]})
    rows = work.repos(fetch, ["team/sub"])
    made, paged = fetch.calls[0]
    assert paged and made.params["include_subgroups"] == "true"
    assert made.params["archived"] == "false"
    assert made.params["with_shared"] == "false"  # GitLab's default adds other namespaces'
    assert rows[0]["ssh_url"] == "git@gitlab.example.com:team/sub/api.git"  # as reported
    assert "cloned" not in rows[0]  # no workspace, no claim either way
    work.repos(fetch, ["team/sub"], include_archived=True)
    assert "archived" not in fetch.calls[1][0].params  # control: archived ones asked for too


def test_rule_a_clone_matches_by_path_without_case_and_must_be_a_git_directory(
    tmp_path: Path,
) -> None:
    (tmp_path / "API" / ".git").mkdir(parents=True)  # a clone, other case
    (tmp_path / "web").mkdir()  # a directory that is not a clone
    (tmp_path / "docs").write_text("a file")
    fetch = Answers(
        {"/api/v4/groups/team/projects": [project(1, "api"), project(2, "web"), project(3, "docs")]}
    )
    rows = {r["project"]: r for r in work.repos(fetch, ["team"], workspace=tmp_path)}
    assert rows["team/api"]["cloned"] is True and rows["team/api"]["clone"] == str(tmp_path / "API")
    assert rows["team/web"]["cloned"] is False
    assert rows["team/docs"]["cloned"] is False


def test_rule_repos_refuses_without_a_group_and_a_missing_workspace() -> None:
    """No default group: an empty list would read as "this group has no projects"."""
    with pytest.raises(ConfigError) as caught:
        work.repos(Answers({}), [])
    assert "--group" in caught.value.message
    with pytest.raises(NotFoundError):
        work.repos(Answers({}), ["team"], workspace=Path("/nonexistent/dir"))


def test_rule_two_groups_one_row_per_project_sorted() -> None:
    shared = project(1, "api")
    fetch = Answers(
        {
            "/api/v4/groups/team/projects": [project(2, "web"), shared],
            "/api/v4/groups/other/projects": [shared],
        }
    )
    rows = work.repos(fetch, ["team", "other"])
    assert [r["project"] for r in rows] == ["team/api", "team/web"]


def test_rule_markdown_escapes_a_pipe_and_says_yes_or_no() -> None:
    text = work.markdown([{"a": "x|y", "b": True, "c": None}], ["a", "b", "c"])
    assert text.splitlines() == ["| a | b | c |", "|---|---|---|", "| x\\|y | yes |  |"]


def test_the_repos_command_takes_its_defaults_from_the_project_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rule: `--group` wins over `[repos] groups`; without either the command refuses."""
    asked: list[str] = []

    def fetch(made: Call, paginate: bool) -> Any:
        asked.append(made.path)
        return [project(1, "api")]

    monkeypatch.setattr(cli, "reader", lambda: fetch)
    runner = CliRunner()
    refused = runner.invoke(cli.app, ["--json", "repos"])
    assert refused.exit_code != 0 and isinstance(refused.exception, ConfigError)
    (tmp_path / "p.toml").write_text('[repos]\ngroups = ["from-file"]\n')
    monkeypatch.setenv("GITLABCTL_CONFIG", str(tmp_path / "p.toml"))
    assert runner.invoke(cli.app, ["--json", "repos"]).exit_code == 0
    assert runner.invoke(cli.app, ["--json", "repos", "--group", "flag"]).exit_code == 0
    assert asked == ["/api/v4/groups/from-file/projects", "/api/v4/groups/flag/projects"]
    shown = runner.invoke(cli.app, ["repos", "--group", "flag", "--format", "markdown"])
    assert shown.stdout.startswith("| project |")


# --- reviews ----------------------------------------------------------------
ME = {"id": 7, "username": "reviewer"}


def note(pid: int, iid: int, at: str, kind: str = "MergeRequest") -> dict[str, Any]:
    return {
        "project_id": pid,
        "action_name": "commented on",
        "target_type": "DiffNote",
        "created_at": at,
        "note": {"noteable_type": kind, "noteable_iid": iid},
    }


def approval(pid: int, iid: int, at: str) -> dict[str, Any]:
    return {
        "project_id": pid,
        "action_name": "approved",
        "target_type": "MergeRequest",
        "target_iid": iid,
        "created_at": at,
    }


def mr(pid: int, iid: int, author: int, **more: Any) -> dict[str, Any]:
    return {
        "iid": iid,
        "title": more.get("title", "Fix the thing"),
        "description": more.get("description", ""),
        "source_branch": more.get("branch", "fix"),
        "state": "merged",
        "author": {"id": author},
        "web_url": f"https://gitlab.example.com/team/api/-/merge_requests/{iid}",
        "references": {"full": f"team/api!{iid}"},
    }


def review_fetch() -> Answers:
    events = {
        "commented": [
            note(1, 10, "2026-03-02T10:00:00Z"),
            note(1, 10, "2026-03-04T10:00:00Z"),
            note(1, 11, "2026-03-03T10:00:00Z"),  # my own merge request
            note(1, 5, "2026-03-03T10:00:00Z", kind="Issue"),  # not a review
        ],
        "approved": [
            approval(1, 10, "2026-03-05T10:00:00Z"),
            approval(1, 12, "2026-03-01T09:00:00Z"),
        ],
    }
    return Answers(
        {
            "/api/v4/user": ME,
            "/api/v4/users/7/events": lambda made: events[made.params["action"]],
            "/api/v4/projects/1/merge_requests/10": mr(
                1, 10, 3, title="ABC-12 fix", branch="feature/XYZ-9-thing", description="and ABC-12"
            ),
            "/api/v4/projects/1/merge_requests/11": mr(1, 11, 7),
            # 12 is gone: a 404, warned and skipped
        }
    )


def test_rule_reviews_are_comments_and_approvals_on_others_merge_requests() -> None:
    fetch, warned = review_fetch(), []
    found = work.reviews(fetch, since=date(2026, 3, 1), warn=warned.append)
    assert found["user"] == "reviewer" and found["authored_skipped"] == 1
    [row] = found["merge_requests"]
    assert (row["project"], row["iid"], row["state"]) == ("team/api", 10, "merged")
    assert row["first_activity"] == "2026-03-02T10:00:00Z"
    assert row["last_activity"] == "2026-03-05T10:00:00Z"
    assert row["actions"] == ["approved", "commented"]
    assert row["tickets"] == []  # no pattern, no tickets: none is guessed
    assert "!12" in warned[0]
    assert found["skipped"] == [{"project_id": 1, "iid": 12, "reason": "gone or hidden"}]
    assert not any("/merge_requests/5" in c.path for c, _ in fetch.calls)  # the issue's note


def test_rule_tickets_come_from_the_pattern_given_once_each() -> None:
    found = work.reviews(
        review_fetch(), since=date(2026, 3, 1), pattern=work.ticket_regex(r"[A-Z]+-\d+")
    )
    assert found["merge_requests"][0]["tickets"] == ["ABC-12", "XYZ-9"]
    assert work.tickets(re.compile("Q-1"), "Q-1 and Q-1", None) == ["Q-1"]
    with pytest.raises(ValidationError, match="from --ticket-pattern"):
        work.ticket_regex("[unclosed")
    with pytest.raises(ValidationError, match=r"from p\.toml: \[reviews\]"):
        work.ticket_regex("[unclosed", "p.toml: [reviews] ticket_pattern")


def test_rule_the_window_includes_both_days_given() -> None:
    """GitLab's `after` and `before` exclude the day they name, so each moves one day out."""
    fetch = review_fetch()
    work.reviews(fetch, since=date(2026, 3, 1), until=date(2026, 3, 31))
    windows = [c.params for c, paged in fetch.calls if c.path.endswith("/events")]
    assert [w["action"] for w in windows] == ["commented", "approved"]
    assert all(w["after"] == "2026-02-28" and w["before"] == "2026-04-01" for w in windows)
    assert all(paged for c, paged in fetch.calls if c.path.endswith("/events"))
    fetch = review_fetch()
    work.reviews(fetch, since=date(2026, 3, 1))
    assert all("before" not in c.params for c, _ in fetch.calls)  # control: no until, no bound
    with pytest.raises(ValidationError):
        work.reviews(review_fetch(), since=date(2026, 3, 2), until=date(2026, 3, 1))
    with pytest.raises(ValidationError):
        work.day("03/01/2026", "--since")


def test_the_reviews_command_reads_the_pattern_from_the_project_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_fetch = review_fetch()
    monkeypatch.setattr(cli, "reader", lambda: fake_fetch)
    (tmp_path / "p.toml").write_text('[reviews]\nticket_pattern = "ABC-[0-9]+"\n')
    monkeypatch.setenv("GITLABCTL_CONFIG", str(tmp_path / "p.toml"))
    set_output(Output(json_mode=True))
    cli.reviews(since="2026-03-01", until=None, ticket_pattern=None)
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["merge_requests"][0]["tickets"] == ["ABC-12"]


def test_rule_one_failing_merge_request_does_not_cost_the_others_their_answer() -> None:
    """A 5xx that outlasted its retries on one merge request used to fail the whole command.
    It is skipped with its reason; control: the readable ones are all there."""
    fetch = review_fetch()
    fetch.table["/api/v4/projects/1/merge_requests/12"] = mr(1, 12, 3)

    def broken(made: Call) -> Any:
        raise ApiError("could not read merge request !10: HTTP 502", status_code=502)

    fetch.table["/api/v4/projects/1/merge_requests/10"] = broken
    found = work.reviews(fetch, since=date(2026, 3, 1))
    assert [r["iid"] for r in found["merge_requests"]] == [12]
    assert found["skipped"] == [
        {"project_id": 1, "iid": 10, "reason": "could not read merge request !10: HTTP 502"}
    ]


def test_rule_a_command_reads_the_host_and_token_once_however_many_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A keyring token started a `secret-tool` per merge request. Control: the reader still
    refuses a write, so nothing that takes one can send it."""
    from opscore.errors import GuardError
    from opscore.rest import Response, Rest

    from gitlabctl import endpoints

    made: list[int] = []

    def answer(request: Any) -> Response:
        return Response(200, b"[]", {"content-type": "application/json"})

    def rest(settings: Any = None) -> Rest:
        made.append(1)
        return Rest("https://gitlab.example.com", transport=answer, sleep=lambda _: None)

    monkeypatch.setattr(endpoints, "rest", rest)
    send = endpoints.reader()
    for _ in range(5):
        send(Call("GET", "/api/v4/x", "x"), False)
    assert made == [1]
    with pytest.raises(GuardError):
        send(Call("POST", "/api/v4/x", "x"), False)


def test_rule_a_refused_token_stops_reviews_instead_of_reporting_nothing() -> None:
    """A revoked token answered 401 on every merge request, and `reviews` said "0 reviewed",
    exit 0. A refused credential is not about one merge request: it stops the run.
    Control: a 404 on one merge request is still skipped and the others answered."""
    fetch = review_fetch()

    def revoked(made: Call) -> Any:
        raise AuthenticationError("HTTP 401", status_code=401)

    fetch.table["/api/v4/projects/1/merge_requests/10"] = revoked
    with pytest.raises(AuthenticationError):
        work.reviews(fetch, since=date(2026, 3, 1))
    found = work.reviews(review_fetch(), since=date(2026, 3, 1))  # control: !12 is a 404
    assert found["count"] == 1 and [s["iid"] for s in found["skipped"]] == [12]


def test_rule_when_every_merge_request_fails_the_command_fails() -> None:
    """All skipped is not "no reviews". Control: one readable is an answer."""
    fetch = review_fetch()

    def failing(made: Call) -> Any:
        raise ApiError("HTTP 500", status_code=500)

    for path in list(fetch.table):
        if "/merge_requests/" in path:
            fetch.table[path] = failing
    with pytest.raises(ApiError, match="none of the"):
        work.reviews(fetch, since=date(2026, 3, 1))
