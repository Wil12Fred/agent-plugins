"""``review-monitor`` — watch a merge-request review requested in a Slack thread.

review-monitor watch https://<workspace>.slack.com/archives/C123/p1712345678000100
review-monitor --json watch <permalink> --interval 300
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from opscore.errors import ValidationError
from opscore.output import get_output

from review_monitor import monitor, sources

app = typer.Typer(
    name="review-monitor",
    help="Watch a GitLab review requested over Slack; print a line when the ball comes back.",
    no_args_is_help=True,
)


@app.callback()
def _root(
    json_mode: Annotated[
        bool, typer.Option("--json", help="One JSON line per event, then one envelope.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Suppress progress on stderr.")] = False,
) -> None:
    """Options every command shares. `--json` goes before the subcommand."""
    from opscore.output import Output, set_output

    set_output(Output(json_mode=json_mode, quiet=quiet))


@app.command("watch")
def watch(
    permalink: Annotated[
        str, typer.Argument(help="The review request's Slack permalink (rule 1: the anchor).")
    ],
    mr: Annotated[
        str | None, typer.Option("--mr", help="The MR URL, when the thread is ambiguous.")
    ] = None,
    ticket: Annotated[
        str | None, typer.Option("--ticket", help="A ticket key for the label.")
    ] = None,
    project_option: Annotated[
        str | None,
        typer.Option(
            "--project",
            help="The project (group/repo) a bare `!123` in the thread belongs to. No default.",
        ),
    ] = None,
    only_thread: Annotated[
        bool,
        typer.Option(
            "--only-thread",
            help="Leave out what is written in the conversation outside the request's thread.",
        ),
    ] = False,
    interval: Annotated[
        float, typer.Option("--interval", min=1, help="Seconds between polls.")
    ] = 120,
    state: Annotated[
        Path | None,
        typer.Option(
            "--state",
            help="A file to read and keep what was already said in, so that a later run does "
            "not repeat it. Without it, nothing is written.",
        ),
    ] = None,
) -> None:
    """Watch a review requested over Slack, as its reviewer or its author.

    Read-only on both sides: it never posts to Slack or GitLab. Every stdout line is an event;
    diagnostics go to stderr. Quiet until somebody else does something: an MR comment, a message
    in the Slack conversation (one outside the request's thread says `judge`: whoever reads it
    decides), new commits if you review it, an approval if it is yours. Pending ones are said once
    at start. Exits 0 when it is merged or closed and, for a reviewer, when you approved or are no
    longer reviewer or assignee; exits 1 after 10 consecutive failed polls. With --json each event
    is one JSON line and the last line is the envelope.

    Needs GITLAB_HOST and GITLAB_TOKEN, and a Slack user token (SLACK_TOKEN, as slackctl).
    """
    out = get_output()
    channel, thread_ts = monitor.parse_permalink(permalink)
    gitlab_settings = sources.gitlab_config()
    slack = sources.SlackThread()
    messages = slack.thread(channel, thread_ts)
    if not messages:
        raise ValidationError(
            "the Slack thread is empty or unreachable — nothing to anchor to (rule 1)"
        )

    if mr:
        project: str | None
        iid: int | None
        project, iid = monitor.parse_mr_url(mr, gitlab_settings.host)
        found_ticket = monitor.first_ticket("\n".join(str(m.get("text") or "") for m in messages))
    else:
        project, iid, found_ticket = monitor.resolve_targets(
            messages, host=gitlab_settings.host, project=project_option
        )
    if not project or not iid:
        raise ValidationError(
            "could not resolve the MR from the thread — pass --mr (rule 2)",
            detail="`!123` resolves only after a group/repo path, or with --project",
        )

    gitlab = sources.GitLab(gitlab_settings)
    us = sources.our_identities(slack, out.warn)
    target = monitor.Watch(
        project=project,
        iid=iid,
        ticket=ticket or found_ticket,
        channel=channel,
        thread_ts=thread_ts,
        me=gitlab.me(),
        slack_me=frozenset(us),
        workspace=permalink.partition("/archives/")[0],
        only_thread=only_thread,
    )
    out.info(
        f"watching {target.label} as @{target.me} every {interval:g}s; "
        + (f"state in {state}" if state else "nothing is written")
    )

    def emit(poll: monitor.Poll | None, text: str) -> None:
        if not out.json_mode:
            monitor.plain_emit(poll, text)
            return
        rows = [e.row() for e in poll.events] if poll and not poll.terminal else []
        over = {"event": poll.terminal if poll else "outage", "text": text}
        for row in rows or [over]:
            line = json.dumps({"label": target.label, **row}, ensure_ascii=False)
            sys.stdout.write(line + "\n")
        sys.stdout.flush()

    code, last = monitor.run(
        target, sources.Live(gitlab, slack), state_path=state, interval=interval, emit=emit
    )
    if out.json_mode:
        out.result(
            {
                "label": target.label,
                "project": project,
                "iid": iid,
                "ticket": target.ticket,
                "terminal": last.terminal if last else "outage",
                "state": str(state) if state else None,
            },
            ok=code == 0,
            error=None if code == 0 else "MonitorOutage",
            message=None if code == 0 else "consecutive poll failures",
        )
    if code:
        raise SystemExit(code)


def main() -> None:
    from opscore.cli import run as run_app

    run_app(app)
