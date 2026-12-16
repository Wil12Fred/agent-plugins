# A session says when it needs you

Status: built for Claude sessions (`claude_sessions.live.needs`, the Sessions app). The notification is
[`session-alerts`](../../apps/session-alerts). Not built: Codex, and the words of a prompt in a terminal session. Two things differ from the
proposal: `needs` also says `open` (a prompt is on the screen), and while it is, nothing is typed
into the session, since an Enter could approve what it asks.

Sessions stop at a permission prompt, a question or a plan, and nobody notices until somebody
opens them. Claude's own apps mark such a session in their list. This says how they know, what
of that can be read on this machine, and the smallest way to show it in ours.

Each fact is marked **[M]** measured on 2026-12-16 with throwaway sessions (Claude Code 2.1.349,
Codex 0.177.4, Linux), **[D]** documented or published by the vendor, **[R]** reported by a user
in a public issue, or **[I]** inferred.

## How Claude knows

Nothing guesses from the screen. The `claude` process knows it has opened a prompt, and says so in two
places: its own state file, and, with Remote Control on, the server the apps read. There are two
different signals:

1. **A prompt is open now** (permission, question, plan, dialog). Exact, and gone once answered.
2. **The last turn ended needing something**, such as a question in plain prose. No prompt is
   open, so this is a judgement about the text, made when the turn ends [I].

## States, and what moves between them

`status` and `waitingFor` are in the session's file; `state` is in `claude agents --json`, for
background sessions only. All rows are [M] unless marked.

| What happens | `status` | `waitingFor` | background `state` |
|---|---|---|---|
| a turn runs | `busy` | | `working` |
| permission prompt | `waiting` | `permission prompt` | `blocked` |
| `AskUserQuestion` | `waiting` | `input needed` | `blocked` |
| plan approval (`ExitPlanMode`) | `waiting` | `permission prompt` | not tried |
| a menu such as `/permissions` | `waiting` | `dialog open` | not tried |
| sandbox or worker request [D] | `waiting` | `sandbox request`, `worker request` | `blocked` |
| turn finished | `idle` | | `done` |
| turn ended with a question in prose | **`idle`** | | **`blocked`** |
| turn ended, a background command still runs | `shell` (file), `busy` (`claude agents`) | | not tried |
| turn ended in an error [D] | not tried | | `failed`, or `blocked` if only you can clear it |

Answering or cancelling the prompt clears `waiting` at once [M]. The vendor's table of values:
[agent view](https://code.claude.com/docs/en/agent-view).

## Where it can be read locally

| Place | Gives | Limits |
|---|---|---|
| `~/.claude/sessions/<pid>.json` | `status`, `waitingFor`, `statusUpdatedAt` | updated within a poll of 0.25 s [M]. Never the question itself [M]. Format not documented |
| `claude agents --json --all` | the same two fields, and `state` | documented [D]; starts a process each time |
| `~/.claude/jobs/<id>/state.json` | `tempo: "blocked"` and **`needs`, the request in words** | background sessions only. Format not documented |
| hook `PermissionRequest` | `tool_name`, `tool_input`, at once | fires for `AskUserQuestion` and `ExitPlanMode` too [M]. Not for a sandbox network request [D] |
| hook `Notification` | `notification_type`, `message` | `permission_prompt` about 6 s later, [M] also for a question; `idle_prompt` about 60 s after any finished turn, needed or not |
| hook `Stop` | end of turn, `background_tasks` | does not say whether something is needed |
| the transcript | nothing while the prompt is open | the pending call was not there yet in any of the three cases looked at [M] |

`needs` read `approve Bash: <command>` for a permission, `answer: <question> (<options>)` for a
question, and the question alone for prose [M]. For an open prompt the file keeps
`state: "working"` with `tempo: "blocked"`, while `claude agents` says `blocked`; only the prose
case writes `state: "blocked"` (and `needsAsk`) [M]. So read `tempo`, not `state`.

[Hooks reference](https://code.claude.com/docs/en/hooks) has the types and their timing.

## What the server and the apps get

- The published Agent SDK (0.3.349, `bridge.d.ts`) gives a worker three states, `idle`, `running` and
  `requires_action`, sent as `PUT /worker`: "`requires_action` on permission prompt, `idle` on
  turn end" [D]. That the CLI's Remote Control sends the same is [I]: its debug log does not print it.
- When a question opened, the CLI sent a `control_request`; when it was answered in the terminal,
  a `control_cancel_request` [M, debug log]. That is how the app can show the prompt and withdraw it.
- The binary names `requires_action_details` beside `worker_status`: probably what is asked [I].
- It describes a row of the session list as having `worker_status`, `lifecycle_status`, an unread
  mark and how the last turn ended, whose `status_category` is `blocked`, `waiting`,
  `completed`, `review_ready` or `failed` (text in the binary, marked internal).
- Push: `/config` has **Push when actions required**, for permission prompts and questions
  ([Remote Control](https://code.claude.com/docs/en/remote-control)) [D].

**What it looks like.** Not settled:

| Client | Mark |
|---|---|
| terminal agent view | yellow icon, group "Needs input" [D] |
| VS Code | "Needs input" label and a dot [D, [changelog](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md) 2.1.334] |
| Remote Control, earlier | the words "Requires Action" [D, changelog 2.1.85] |
| web | amber dot for an open question; a prose question showed nothing [R, [issue](https://github.com/anthropics/claude-code/issues/92212)] |
| phone | a green dot when online [D]; a blue unread dot, with no separate mark for "needs input" [R, same issue, iOS] |

No source found describes a raised hand. It may be a newer or Android mark for `requires_action` [I].
A screenshot of it next to a session known to be waiting would settle it.

## Codex

- **The signal exists in its app-server** [D]: a thread's status is `active` with `activeFlags`
  `waitingOnApproval` or `waitingOnUserInput`, sent as `thread/status/changed`; the request itself
  is `item/commandExecution/requestApproval`, `item/fileChange/requestApproval`,
  `item/permissions/requestApproval` or `item/tool/requestUserInput`
  ([app-server](https://developers.openai.com/codex/app-server)).
- **Hooks:** `PermissionRequest` runs when it is about to ask [D, [hooks](https://developers.openai.com/codex/hooks)].
  `notify` only reports `agent-turn-complete`; `tui.notifications` also has `approval-requested`,
  but only as a terminal notification [D].
- **Not in its files:** with an approval open, the transcript ended in an unanswered tool call, which a
  slow command would also leave, and **our list said `idle`** [M, one session run with `--no-daemon`].

## Proposal

### What exists

A Claude row already says `status: "waiting"` in `agent-sessions sessions list`, for sessions in a
terminal and in the background [M]: the engine passes the word through. `tmuxworker.waiting()`
already reads `waitingFor` so as not to type into a prompt. What is missing is the reason, the
prose case and Codex.

### The field

A row gains `needs`:

```json
{"status": "waiting", "needs": {"kind": "permission", "text": "approve Bash: make check", "since": 1790000000}}
```

- `kind`: `permission`, `answer` or `dialog`. An unknown `waitingFor` is `dialog`: never dropped.
- `text`: what is asked, or `""` when the engine cannot say.
- `since`: epoch seconds, from `statusUpdatedAt`, or the job file's `updatedAt`.
- `null`: nothing is known to be needed. **Key absent: this engine cannot tell**, as Codex today.
  The two must not look the same.

`status` keeps its meaning. A prose question is `idle` with `needs`, since a message can be typed
there; `waiting` means that typing would answer a prompt.

### Where it goes

1. `claude-sessions/live.py`: one function from a session file and its job file to `needs`. It uses
   `waitingFor` for the kind, and the job's `needs` for the text when `tempo` is `blocked`.
   `tmuxworker.waiting()` uses it too, rather than a second reading of the same fields.
2. `claude-sessions/listing.py`: the field on live rows, and on a background session that is blocked
   with its process gone.
3. `agent-sessions` passes it on. Any API in front of it that lists its fields by name must add it.
4. The phone app: a mark with words ("Needs your approval", "Asks you something"), those rows first, and
   one notification per episode, keyed by session and `since`. `notices.py` already has that rule
   for workers.

`activity.py` and `remotecontrol.py` do not change: the transcript does not hold the pending call,
and being reachable is another question.

### Left out of the first version

- **The text for a terminal session.** Only a `PermissionRequest` hook gives it, which means
  changing the user's settings. Until then the mark says the kind.
- **A prose question in a terminal session.** Locally it is the same as a finished turn. Guessing from a
  question mark would raise false alarms.
- **Codex.** Either its `PermissionRequest` hook or reading `activeFlags` from the shared app-server.
  Decide after measuring the second, which needs no change to settings.
- **Answering from the phone.** The mark opens the session; approving is another design.

## Acceptance criteria

- A permission prompt, an `AskUserQuestion` and a plan each give `needs` with the right `kind` within
  one listing, and `null` in the next listing after the answer.
- A background session that ends its turn asking in prose gives `status: "idle"` and
  `needs.kind: "answer"` with the question.
- Controls: a finished turn, a running turn and a turn with a background command give `null`.
- A Codex row has no `needs` key until its engine can tell.
- A state file left by a dead process gives nothing. A missing or malformed job file gives the kind with
  an empty text, not an error.
- One prompt gives one notification however often the list is read; a second prompt gives another.
- A recorded file of each case is a test fixture, with invented text.

## Uncertain

- The session and job files are not a documented interface, and may change with any version.
  `claude agents --json` is the documented fallback: it loses the text, not the fact.
- Whether an error only a person can clear (an expired login, a usage limit) shows in an
  interactive session's file: not tried.
- What a parked session's two files say during a prompt: `tmuxworker.waiting()` trusts the job's
  process, not the pane's; this was not measured again.
- `text` may hold a command or a path. It would leave the machine in a push, so a notification should
  carry the kind and the session's name only.
- Whether a Codex client attached to the shared app-server sees the threads of every other terminal.
