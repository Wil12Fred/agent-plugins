# ui-review

Whether an app is clear, consistent and accessible, checked on the running app against published
references rather than taste.

| What | Answers |
|---|---|
| skill `reviewing-an-interface` | how to review a screen: the tasks and states to walk, what to measure, the seven principles of ISO 9241-110:2020, WCAG 2.2 on a phone, and how to write and rank a finding |
| agent `interface-reviewer` | does that review on an emulator or a test browser, in its own context, and reports; it never edits (Claude Code only: subagents do not load in Codex) |
| skill `designing-an-interface` | how to propose a screen or a component before it is built: the brief, the rules looked up, two options and one, the proposal with what each choice rests on and what a test should assert, a picture when it helps |
| agent `interface-designer` | makes that proposal in its own context; writes only the proposal and its picture, never the app's code (Claude Code only) |
| MCP server `books` | the course books (interaction, UX, visual design) at `${UI_REVIEW_BOOKS_MCP_URL}`, which the machine sets: how they are searched and cited is [`references/books.md`](skills/reviewing-an-interface/references/books.md). Unset, the reviews go on with the bundled references and say so. Claude Code only: a Codex session reaches the books through the `ui-ux` worker |
| `scripts/ui_dump_check.py` | from an Android `uiautomator` dump: controls under 48 dp, without a name or sharing one; and the contrast of two colours |

It names and paraphrases the standards; their text is not reproduced, and a review never certifies
conformance. `[ours]` marks advice that is not the source's.

## As a worker, one per front end

[`workers/ui-ux`](../../workers/ui-ux) runs the same method as a session of the session manager,
`ui-ux-<front>`, which any session may start and talk to (the sessions MCP's `session_start` and
`session_send`, from Claude Code or Codex), and which keeps that front end's context between
questions. What the machine adds is in the profile's header.
