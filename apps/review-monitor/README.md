# review-monitor

Watch a GitLab merge-request review that was asked for in Slack, **whether you review it or asked for
it**, and print a line only when somebody else does something. It exits by itself when the review is
over. Read-only on both sides: it never posts to Slack or GitLab.

```bash
review-monitor watch https://<workspace>.slack.com/archives/<channel>/p<16 digits>
review-monitor watch <permalink> --interval 300 --mr https://<host>/<group>/<repo>/-/merge_requests/123
review-monitor --json watch <permalink>
```

Run it in the background and treat each stdout line as an event; stderr is diagnostics.

## The rules

1. **The Slack thread is the anchor.** No permalink, or an empty thread, and it refuses. A
   permalink to a reply (`?thread_ts=`) anchors on its thread.
2. **The MR comes out of the thread**, follow-ups included, most specific first: an MR URL on
   `GITLAB_HOST`; then `group/repo !123` (path and number on one line); then, only with
   `--project group/repo`, a bare `!123` (one after that repo's name wins). `word !123` alone
   resolves nothing: the word is as likely to be prose ("please review !123") as a repository.
   A link to another GitLab host is refused, not watched on the wrong one; hosts compare
   without case or the default port. A ticket-shaped key
   (`ABC-123`) in the thread labels the events; `--mr` and `--ticket` override.
3. **Quiet until somebody else acts.** Which side you are on is read from the MR: its author is you, or not.

   | | You review it | You asked for it |
   |---|---|---|
   | A comment on the MR | yes | yes |
   | A message in the Slack conversation | yes | yes |
   | New commits | yes | no: you pushed them |
   | An approval, or one taken back | no | yes |

   What is pending at start is said once. GitLab's system notes (pushes, labels) never count, and
   neither does what you post, as yourself or as your Slack app (its ids are read from
   `SLACK_BOT_TOKEN` when set); another bot's post is reported by its name.
4. **It exits 0** when the MR is merged or closed; and, if you review it, when you approved or are
   neither reviewer nor assignee any more. Never having been either is not "any more": a review asked
   for in Slack without adding you in GitLab is watched until your approval, a merge or a close.
   **It exits 1** after 10 failed polls in a row, and says so on stdout:
   silence never stands for an outage. An answer of the wrong shape counts as a failed poll.
   A failure that waiting does not heal (a 404, a rejected token, a missing Slack scope) stops
   it at once, with one event and that error's own exit code.

## The whole conversation

People answer in the direct message as often as in the thread, so it listens to the **conversation** the
request was written in, from the request on: its messages, and the replies in threads begun since. A
reply in a thread older than the request is not seen.

It does not guess what a loose message is about. Each event says `turn`:

- **`yours`**: surely about this review. An MR event, or a reply in the request's thread.
- **`judge`**: written near it. Whoever reads the event decides: if it is not about this review, do
  nothing and go on waiting.

In a busy channel that is a line per message. `--only-thread` leaves out everything outside the request's
thread.

## Events

With `--json`, one line per event, and the last line is the envelope:

```json
{"label": "ABC-123 widget!351", "event": "slack_message", "turn": "judge", "author": "U0…", "text": "…",
 "link": "https://…/archives/D0…/p…", "channel": "D0…", "ts": "…", "thread_ts": "…",
 "in_request_thread": false, "new_thread": true}
```

| `event` | Also has |
|---|---|
| `slack_message` | `channel`, `ts`, `thread_ts`, `in_request_thread`, `new_thread` (not a reply) |
| `gitlab_comment` | `note_id` |
| `gitlab_commits` | `from_sha`, `to_sha` |
| `gitlab_approved`, `gitlab_unapproved` | |
| `merged`, `closed`, `approved`, `unassigned`, `error`, `outage` | the end: only `label` and `text` |

`text` is cut at 220 characters: the link has the rest.

**It writes nothing unless you name a file.** What was already said is kept in memory, so a
restarted monitor says what is pending once more, and cannot tell that commits came, or that you
stopped being a reviewer, while it was down. With `--state FILE` it keeps that (seen note ids, seen
Slack ts, last head sha) in the file, and a later run goes on from there:

```bash
review-monitor watch <permalink> --state path/to/this-review.json
```

Where the file goes is the caller's to decide: one per review. It is made when it is not there, and
written whole after the events were printed, only when the whole poll succeeded. A file that holds
something else, or another review's state, is refused and left as it is.

## Configuration

| Variable | What |
|---|---|
| `GITLAB_HOST` | The GitLab host, e.g. `gitlab.example.com`. **No default**: unset refuses. |
| `GITLAB_TOKEN` | A personal access token with `read_api`. |
| `SLACK_TOKEN` | A Slack user token able to read the conversation and its threads (`im:history`, or `channels:history` / `groups:history` in a channel), via [`slackctl`](../slackctl). |
| `SLACK_BOT_TOKEN` | Optional: your Slack app's token, only to recognise its posts as yours. |

`GITLAB_HOST` and `GITLAB_TOKEN` are the names `glab` reads too. A missing value exits 2 and
names the variable; a refusal about the thread exits 7.

## Where it sits

It imports `opscore` (REST calls, errors, output) and `slackctl` (the Slack client and its
token rules), and nothing else of ours. Tests: `uv run pytest` here, no network.
