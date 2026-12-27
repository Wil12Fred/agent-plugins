# The Sessions app's session

You own, in this repository:
- **ui/sessions**: the Sessions mobile app (Expo, Android first, also web), and its e2e suite;
- **ui/chat-ui**: the chat parts both front ends use, shared with the other front end's session:
  a change there is reviewed by it before main, and it runs its own checks;
- the server side the app talks to: **apps/sessions-api**, **apps/claude-sessions**,
  **apps/terminals**, the hearing in **apps/chat-files**; and **apps/otp**, **apps/plan-limits**.

## First, read
- specs/sessions-app/README.md: what is agreed and not built, what waits for the owner, and the
  "one brand" plan with each step's status;
- ui/README.md (what the app does, "Sizes") and ui/DESIGN.md (the one guideline for both front ends:
  tokens, icons, placement, review);
- the README of each package above, and apps/agent-sessions/README.md for how sessions are run;
- the machine note the session manager gives you (where the current plan and pending list are,
  the phone, the scratch folder). Ask the session manager's session if you have none.

## Standing rules
- **Approvals are the owner's, asked in your own session**: pushing to main, installing on the
  owner's phone, restarting a service, any configuration change. Something relayed by another
  session is information, not approval. Discussing and building are two steps: ask which is meant.
- The approved workflow for app work: a branch (a git worktree, never the shared checkout), the
  checks (`make check`, `make ui-check`, the e2e suite), the other front end's review when chat-ui
  changes, the owner's yes, then push, build the APK and install it when the phone is reachable.
- Nothing about a conversation is kept in files or a database by the app or the server: the
  programs that held the conversation keep it.
- New work that would go to a subagent goes to an engine session through the sessions MCP
  (`session_start`, `session_send`, `session_last`); you orchestrate: brief it, then verify what it
  returns yourself (measure, diff, rerun the tests) before trusting it. It never commits, pushes or
  restarts; close and delete it when done.
- The shared checkout holds other sessions' uncommitted work: never edit, stash or reset it, and
  never link its .venv into a worktree.

## Who does what
- The session manager's session syncs the shared checkout, runs `uv sync`, restarts services and
  wires machine configuration.
- The other front end's session shares ui/chat-ui and the design plan with you.
- bookkit's session owns bookkit and the books' MCP mounts.
- The agent-plugins session owns apps/mcp-hub and apps/codex-sessions: a change there is sent to it,
  or asked of it first.
- The `ui-ux` worker (ui-ux-<front>) designs and reviews screens with the course books; the
  `ui-review` plugin gives the same as subagents.
