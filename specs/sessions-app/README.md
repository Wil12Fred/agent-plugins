# The Sessions app: decisions taken, and the ones that wait

Status: in progress <!-- proposal | approved | in progress | done | postponed -->
Source: the owner, 2026-12-16

What the app does is in [`ui/README.md`](../../ui/README.md). Here is what is agreed and not built, and
what only the owner can decide. A decision leaves this file when it is taken and built.

## Waiting for the owner

| Decision | Recommended | Meanwhile |
|---|---|---|
| Notices: Undo after archiving a closed session? | Yes | Not built: [`app-notices`](../app-notices/README.md) |
| Notices: how long a passing one stays, 4, 6 or 10 s | 6 s | Not built |
| Notices: a failure's words in red, or in the usual colour with a red edge and "!" | Usual colour, red edge | Red words |
| Are 1.4 MB more (28.3 to 29.7) fine for pictures and recordings? Most of it is two decoders, AVIF and GIF, that might be left out of the build | Keep them | They are in |
| Should what is written and not sent outlive the app? It is kept in memory: Android may end the app, and nothing of a conversation is kept on the phone | No. If yes, the words alone, gone when sent | In memory |
| Should "Show closed" be remembered between launches? | No | It starts at Active |
| Should Sessions show pictures in an answer? Its server has no route that serves a file | Only files a session puts in one folder made for it | "Image not shown:" and its description |

## Permission mode, from the + menu

Agreed with the owner:

- From the app a session goes between **manual, accept edits, plan and auto**.
- **No session is put in "don't ask" from the app.** One may be started in it by its configuration. It
  is shown as it is; it can be left, after a question that says that it does not come back from here.
  The same holds for "bypass permissions". The server's route refuses both, not only the app.
- The entry shows only when the session can tell its mode. It is not changed while a turn runs or
  something is asked, nor in a worker, whose profile sets it.

- In VS Code, whose terminal cannot be read, the last mode known is shown and not changed.

Built: the app, the route (`POST /v1/sessions/<sid>/mode`) and the command (`agent-sessions sessions mode`).

## Which sessions are listed

From the owner's wish and a proposal of the `ui-review` agent, 2026-12-16. Most sessions are closed (87 of 98
that day), so they are asked for.

| What | Rests on |
|---|---|
| Closed sessions are hidden, unless one needs somebody, has a draft, or was opened here since the app started; a search looks through them all | The owner. The exceptions: what one has just read or written to must not vanish |
| "Show 87 closed" stands in the line of the count, and shows them with one tap | ISO 9241-110, self-descriptiveness: it says that some are hidden, and how many |
| Active, Active and closed, and Archived are one choice, in the filters' last tab | The owner's wish; an icon or a menu in the head would be a second place for the same choice |
| Archived counts as a filter that is on, with its chip; the closed ones do not | It narrows; showing more does not |
| A chat that only talks is idle, never closed | It has no program to close between two messages |

## Agreed and not built

- **Keep an accepted message sent when the connection drops.** If the server has accepted a
  message and the app loses its connection while waiting for or receiving the reply, keep the
  message in the conversation and out of the composer. Recover the reply or its current state
  when the connection returns, without sending the message again. If the send is confirmed to
  have failed, restore the text and attachments so the person can retry.

- **Restart a session** a person opened: close it and open the same conversation again, in tmux. The
  question before it says that the old window loses the session.

## To check

- A form answered from the app: a refusal, one typed half way, and an editor's terminal have tests with a
  scripted command only.

## One brand with the other front end (agreed 2026-12-27)

Both front ends on chat-ui (the Sessions app and the other app) read as one brand, and no front-end
code or logic is written twice: what both draw lives once in `ui/chat-ui`; an app keeps only what is
its own. Designed by the `ui-ux` worker from the course books, merged with both apps' inventories,
and approved step by step by the owner. Each step is a branch, reviewed by the other front end's
session (which runs its own checks), the owner's yes, then main; `ui/DESIGN.md` is amended in the
same change. e2e in both apps at 360 and 412 wide, light and dark.

The owner's choices: the plan's limit boxes in the header, on the right (`Chats [37% claude]
[8% chatgpt] + ⋮`); the other app's palette as the base for both (the app keeps its `claude` and `codex`
edges); the person's own message solid accent; ⋮ opens a bottom sheet in both apps.

| # | Step | Builds | Status |
|---|---|---|---|
| 0 | Sessions only: limit boxes in the bar, field edge ≥ 3:1, a box named as it reads | sessions-app | on main (4ad65c0) |
| 1 | One palette, theme choice, useStyles, contrast pairs | the other app's session | on main (d375f2a) |
| 2 | Accessibility base: announce, moveFocus, web helpers, inert background | the other app's session | to do |
| 3 | `AppBar` and `AppBarButton`; Icon clock, filter, chevron; `TYPE`, `APP_BAR_HEIGHT`; titleLines, `beside` dropping at `dropAbove`, `below`, aria-level, focusRef | sessions-app | done (56101ee) |
| 4 | Button, Field, Check/OptionRow (the other app's kit); Segments, Chip | both | to do |
| 5 | Sheet (the other app's BottomSheet + Panel's onBack), Ask dialog, Row, Card | the other app's session (Sheet, Row, Card), sessions-app (Ask) | to do |
| 6 | State lines: Notice, Snackbar, Loading with words, LoadFailed with Retry, empty with its action, Blocking | the other app's session | to do |
| 7 | API helpers: normalizeBase, call with timeout and `{code, message, fix}`, the reconnecting follow | sessions-app | to do |
| 8 | Formatting and state hooks: clock, duration/ago, formatMB; useDraft, useOneAtATime, ActivityLine, FontScaleProvider | both | to do |
| 9 | (later) the other app's WebRTC and pieces ears into chat-ui as `Ear` implementations | the other app's session | proposed |

What a step must not break in the other app (its exercise formats, its sheets, its Listen player, its
typed errors) is checked by its session on the step's branch. Only a device shows: the maker's font
width, font padding in the 36 dp boxes, TalkBack's order and names, the gap between boxes for a
finger, insets, how motion feels.

Words: "Settings"; "More options" as ⋮'s name everywhere.
