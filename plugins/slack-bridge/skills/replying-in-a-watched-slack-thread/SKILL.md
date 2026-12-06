---
name: replying-in-a-watched-slack-thread
description: >
  Use when this session was handed a Slack message or thread by the session manager, or is
  asked to read or answer one — choosing the tool, choosing the reply kind (answer, ask,
  escalate), giving the sources an answer is checked against, and editing a reply already
  posted. Do not use for Slack work no route hands to a session (searching a workspace,
  creating channels, reacting), and not for recording what became of the item — that is
  `agent-sessions:working-a-dispatched-item`.
---

# Replying in a watched Slack thread

The session manager handed this session a Slack thread. Everything said back goes through
**the bridge's own MCP tools**, under the identity the bridge runs as, in that thread.

## Use the bridge's tools, and only those

| Tool | For |
|---|---|
| `slack_read_thread` | the parent message and every reply of one thread (`channel`, `thread_ts`) |
| `slack_read_channel` | the latest top-level messages of a watched channel, each with `reply_count`; open one with `slack_read_thread` |
| `slack_reply` | post in the thread (`channel`, `thread_ts`, `text`, `kind`, `sources`) |
| `slack_edit` | replace the text of a reply this identity posted, checked like a new reply |

**Never post through another Slack integration** — a workspace connector, an assistant's
built-in Slack tools, a webhook. They post as a different identity, often with a footer
that says so, the bridge does not see the message, and nothing checks it. If the bridge's
tools are not available in this session, say so and stop: do not fall back.

Only **watched** channels can be read or answered. A refusal that names the channel means no
route watches it; it is configuration, not something to work around with another tool.

## Pick the kind before writing the text

| `kind` | When | Checked |
|---|---|---|
| `answer` (default) | the reply states a fact: how something behaves, what the data shows, what was changed | yes — must pass the configured grounding check |
| `ask` | the reply asks for something missing: an id, a screenshot, a date | no |
| `escalate` | the reply hands the matter over: a ticket, another person, another session | no |

A reply that states a fact **is** an answer, whatever it is called. Labelling it `ask` to skip
the check is the failure the check exists for.

## An answer carries its sources

`sources` are the references that support the answer — a file and line, a commit, a ticket,
the output of a command. They are **checked, never posted**: the reader sees the text, the
check sees text plus sources.

When the check refuses, the answer was not posted. Either cite a source that verifies it, or
post what you actually know as `ask` (for the missing data) or `escalate` (for the hand-off).
Do not reword the same claim until it passes.

A deployment with no check configured refuses every `answer` unless the check is explicitly
`off`; that refusal says so, and `ask`/`escalate` still work.

## Keep it a thread reply

- One reply per turn of the conversation, in the thread you were handed — never a top-level
  message.
- At most 3,500 characters. Longer means it belongs in a document; link it.
- Write for the person in the thread, in their language, without internal paths they cannot
  open.
- To correct a reply, `slack_edit` it rather than posting a second one that contradicts the first.
