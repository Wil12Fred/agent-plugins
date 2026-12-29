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
