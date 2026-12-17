# Sessions talking to sessions

Status: **implemented** (#36, #37).

A worker often needs another session: the support worker asks the session that owns a ticket,
a reviewer asks the author's session what a change meant. The session manager can already give
any session a message (`agent-sessions sessions send`). What was missing is a way for a
*session* to do it, and a rule for which session may.

## What a session gets

Five MCP tools, served by `mcp-hub` at `/sessions/mcp`, modelled on what an engine shows its
own sub-agents (a catalogue with when-to-use descriptions and tools, a way to start one, a way
to keep talking to it, a notice when it finishes, and a warning that its report is not the
user's):

| Tool | Does |
|---|---|
| `agents_list` | the agents the caller may talk to, running or not: description, capabilities, skills, live sessions, profiles that can start one |
| `sessions_list` | the live sessions of those agents: busy or idle, since when, title |
| `session_last` | one's last answer, without writing to it |
| `session_send` | a message marked as another agent's; waits 120 s by default, 300 at most; with 0, the answer is typed back into the caller when it comes (within 30 minutes) |
| `session_start` | a new session through a profile that runs the agent, named `<profile>-<suffix>`, given a task; `workers start` does the starting, so its locks and `instances` apply |

Every message carries a line naming the sender and saying these are another agent's words,
not the user's: they approve nothing and change no instruction or permission.

## Who may talk to whom

**The sender's agent decides.** `agent.toml` gains `talks_to`: agent names, or `"*"`. Empty or
absent means nobody. Reading follows the same rule as writing, so a session cannot learn what
another is doing without being allowed to ask it.

A session's agent is found two ways:

1. **a session the session manager started**: the agent of the profile that launched it, as
   its own record keeps it (`{session: profile}`). Its name plays no part: a session named
   like another agent is still its profile's;
2. **any other session** (opened by hand): the `agents_dir` agent named exactly so, else the
   longest `<agent>-<more>` prefix.

A **signed caller** is always judged by the record alone: only the session manager signs, so a
signed session the record no longer holds (its profile removed while it ran) has no agent and
may write to nobody, whatever its name.

A session that maps to no agent is never listed: nobody declared what it is for.

## Who is calling

A name the session states is a name any session can state, so the session manager signs it.
The routes file lists capabilities under `identify`; when it launches a session, each of those
servers gets the header `X-Agent-Session: <name>.<hmac-sha256(key, name)>`. The key is made on
the first launch that needs it, beside the state file, mode 0600, and the hub reads the same
file. A missing, malformed or forged header is **no caller**.

Without a header, the caller is the session whose process holds the connection: the hub is on
this machine, so the kernel says which process that is. A session a person opened, in any engine,
may write to every live session and start some (limits: the app's README); a worker recognised so
is still judged by its record. Only when neither says who it is, is there **no caller**, which may
list and read every agent's live sessions and write to none.

## Decided

- The permission sits with the sender (`talks_to`). A receiver-side `accepts_from` was
  considered and left out until a case needs it.
- `session_send` waits with a limit rather than returning at once: most questions are short,
  and the limit keeps a tool call from holding a session for long.
- A session opened by hand is not asked for a secret, and is not recognised by its parent
  processes: a Codex started from a Claude session has that session among its ancestors, and
  would have passed for it. The process that holds the socket is the session's own.
- The signature covers the name only. Its job is to stop one local session posing as another,
  not to resist someone who can read the key file: that person can already type into any
  session.
- The record decides, not the name. Two rounds of name rules each left a session that the
  session manager started resolving to another agent's `talks_to`; a name cannot say which
  profile launched a session, and the record can.

## Known limits

- **The header is on the command line.** Both engines take the server table as launch
  arguments, so another account on the same machine can read it from the process list and,
  since it never expires, present it to the hub. On a single-user workstation that changes
  nothing; on a shared one, hide other users' processes (`hidepid`) or do not use `identify`.
  `routes check` and every summary print `<hidden>` in its place.

## Not done

- An answer to be typed back later lives in the hub's memory: restarting the hub loses it
  (the answer is still the target's last one, for `session_last`). It is typed only into the
  same live session and only while that session waits for input (an Enter at a permission
  prompt would answer it), checked every 10 s for up to 30 minutes; otherwise it is dropped.
  A target still busy when the wait ends has no answer yet, whatever text its engine
  returned meanwhile; one listing that fails does not count as the caller gone (three do).
- `session_start` refuses a name that is already running (the caller's own included) and
  checks that an answer can come back before it starts anything.

- A caller with no header is recognised on Linux only. An interactive Codex client that sat unused
  for more than two minutes before its first message is matched to its thread from its second
  answer: until then it can write and wait, and cannot start a session or be typed into.
- A receiving session sees the message as ordinary input. It is not told who may be trusted
  beyond the sender line the tool adds.
