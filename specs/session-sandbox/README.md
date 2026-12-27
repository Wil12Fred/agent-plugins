# Who said yes: approvals a session can trust, and the sandbox that makes them hold

Status: **proposal, not built.** A definition to discuss; nothing here is configured or implemented.
The inventory of one machine's projects against it is kept outside this repository, because it
names them.

## The problem

Many sessions (Claude Code and Codex, on hosted or local models) run on one machine as one Unix
user, and they act on each other's behalf. Some actions need the person's approval: a push to
`main`, a service restart, a change to a configuration file. Today an approval given in one
session cannot be checked by another:

- a message from another session saying *"the person approved"* is, by the engines' own rules,
  never the person's consent, and it should not be: a session that read an injected instruction in
  a ticket, a page or a PDF would say exactly that;
- the person's own words are in the first session's transcript, marked `origin: human`, but every
  session can write every transcript;
- messages between sessions are delivered by typing into the other session's terminal
  (`tmux send-keys`), and what is typed that way is recorded as **human**. Neither the engine nor
  a `UserPromptSubmit` hook can tell it from the keyboard.

So the person is asked to approve again in each session, and with twenty sessions that means
finding which of them is waiting.

## What the sources say

| Source | What it means here |
|---|---|
| The confused deputy (Hardy, 1988) | A session that acts on authority carried in a message is a confused deputy. Hand out capabilities; do not check claims. |
| Trusted path / secure attention key | An approval needs an input path only the person can drive. A terminal any process can type into is not one. |
| The "lethal trifecta" (Willison, 2025) | Filters that stop most attacks still fail. Remove a leg: here, the power to write into another session's input. |
| CaMeL (Debenedetti et al., 2025) | Keep the trusted channel apart from untrusted data, and enforce it outside the model with provenance tags. That is `human` vs `peer`. |
| MCP elicitation, URL mode | A sensitive confirmation can happen out of band, never passing through a model's context. |
| Claude Code cross-session messaging | Already labels each message `human` or `peer`, with the sender's pid verified by the kernel. A `peer` message never answers a permission prompt. Only the terminal path skips that label. |
| Claude Code sandboxing docs | *"Bash sandboxing isn't a security boundary"*: it confines the shell tool only. |

References: https://en.wikipedia.org/wiki/Confused_deputy_problem,
https://en.wikipedia.org/wiki/Secure_attention_key,
https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/, https://arxiv.org/abs/2503.18813,
https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation,
https://code.claude.com/docs/en/cross-session-messaging, https://code.claude.com/docs/en/sandboxing.

## The shape of the answer

Three layers, each useful alone and each making the next one meaningful:

1. **Labelled delivery.** Sessions stop typing into each other's terminals. Messages go through a
   channel that labels where they came from: the engine's own cross-session channel, or the
   sessions MCP (`session_send`), which must never write into a pane. Only the coordinator and the
   application's server deliver into terminals, and they mark what they deliver as another
   session's words.
2. **A sandbox around every session but the coordinator.** It takes away the power to reach the
   terminals and to rewrite transcripts or settings. With 1 and 2, `origin: human` in a sandboxed
   session's transcript means the person typed it.
3. **Approvals with a code only the person has**, for the actions that must hold even against a
   session that tries to forge them: a small service running as **another system user** keeps the
   secret, the code comes from the person's phone (TOTP), and the service signs the approval for
   one action.

## 1. Labelled delivery

- The coordinator (one interactive session, and the application's server) is the only writer into
  terminals. What it delivers starts with a fixed mark naming the sending session, the same mark
  the application already shows.
- The sessions MCP tools never call `send-keys`; `session_send` queues for the coordinator. A hub
  tool that types into panes would bypass every layer below, since MCP servers run outside any
  sandbox.
- A message without the mark, arriving any other way, is still the person's. A message with the
  mark is a peer's and approves nothing.

## 2. The sandbox

### What each engine offers on Linux

| | Claude Code | Codex |
|---|---|---|
| Mechanism | bubblewrap + seccomp, for the shell tools and their children | bubblewrap + seccomp (`codex-linux-sandbox`) |
| Writes | the working folders and `$TMPDIR`; more with `sandbox.filesystem.allowWrite` and `Edit(...)` rules | `sandbox_mode = "workspace-write"`, `writable_roots`; `.git` and `.codex` read-only |
| Network | a proxy filtering by host (`sandbox.network.allowedDomains`) | off unless `network_access = true` |
| Unix sockets | all blocked (`socket(AF_UNIX)`), or all allowed (`allowAllUnixSockets`); no per-path rule on Linux | standalone Unix sockets blocked |
| The model's way out | `dangerouslyDisableSandbox`, closed by `allowUnsandboxedCommands: false` | `--sandbox danger-full-access`, `--yolo` |
| What cannot be loosened by a session | managed settings (`/etc/claude-code/managed-settings.json`, path to verify) | `/etc/codex/requirements.toml` (`allowed_sandbox_modes`, `allowed_approval_policies`) |
| Outside the sandbox | Read, Edit, Write, WebFetch, hooks, MCP servers, `!` commands, excluded commands | hooks (unverified), MCP servers |

Sources: https://code.claude.com/docs/en/sandbox-reference, https://code.claude.com/docs/en/settings,
https://openai.com/index/inside-the-codex-sandbox/, the Codex docs on sandboxing, managed
configuration and hooks.

### Rules of the design

- **Every session but the coordinator is sandboxed, including the ones the person opens by hand.**
  A session opened without it is a model that reads untrusted text with the power to type into the
  others: the guarantee is only as strong as the least confined session. So it is set where a
  session cannot loosen it (managed settings and `requirements.toml`), and the coordinator is the
  declared exception, not an omission.
- **`allowUnsandboxedCommands: false`** and, for Codex, `danger-full-access` and `never` forbidden.
- **The shell sandbox is not enough, because the file tools are outside it.** Transcripts
  (`~/.claude/projects`, `~/.codex/sessions`), settings files, `~/.config/systemd`, `~/.local/bin`
  and the hooks' scripts are also denied to Edit and Write by permission rules
  (`permissions.blockWritesOutsideWorkingDirectories`, `deny` rules), and stay unreachable from
  the shell by the sandbox.
- **Prefer a permission inside the sandbox over an exception.** `uv sync` needs a cache folder and
  a package index, not freedom. Each entry in `excludedCommands` runs with the user's full power.
- **Never exempt something that runs code the session can write**: `make`, `uv run`, `npm run`,
  `systemctl --user` (a unit file is code), `git` with hooks or `-c core.sshCommand`.
- **Each session gets its own working folder.** A session whose folder is the home directory is
  not confined by "writes only to its folder".
- **Cross-repository work names each repository**, never a whole tree of them.
- **A test that needs its own tmux server** sets `TMUX_TMPDIR` inside the sandbox; the person's
  terminals stay out of reach.

### What it breaks, and where that work goes

From one machine's transcripts, by kind (counts in that inventory):

| Need | Inside, with | Or |
|---|---|---|
| package installs, builds, tests | cache folders writable, the registries' hosts | — |
| git commit, worktrees | the repository and its `.git` writable | — |
| git push over ssh | — the ssh agent is a Unix socket | an exception for `git push` only, with hooks run inside; or push over HTTPS through the proxy (to test) |
| local services' HTTP ports | localhost allowed | — |
| databases and caches over raw TCP, cluster exec and port-forward | not through an HTTP proxy (to test) | the server-side tools (an MCP server) do it instead of the shell |
| `systemctl --user`, unit files | — | the coordinator, with the person's approval |
| devices (an emulator, a phone over adb), a browser's own sandbox | — | the coordinator, or a declared exception per session |
| `sudo` | refused, correctly | the person |
| reading transcripts (the session manager's own tests) | — | tests run against a fixture home |
| typing into other sessions | — | labelled delivery (1) |

## 3. Approvals with a code

For actions that must hold even against a session that tries to forge them.

- **The service**: small, no model, running as its own system user (systemd `DynamicUser=yes`), so
  no session can read its files or its memory (`ptrace_scope` 1 already blocks attaching between
  unrelated processes; another uid blocks the rest). It keeps a signing key and the person's TOTP
  secret.
- **Pending requests in one place.** A session asks `approval_request(action)` and gets an id. The
  person lists every pending request from anywhere (a command, the application, or the
  coordinator), instead of looking for it in each session.
- **The answer** is `yes <id> <six digits>` typed in any session, or given in the application. The
  `UserPromptSubmit` hook (both engines have it) passes it to the service; the service checks the
  code, once, and signs `{id, action, time}`.
- **The check**: the session about to act calls `approval_check(id)` and acts only on a valid
  signature for that exact action. A rule in the session plugin says so: an approval is what
  `approval_check` confirms, for that action only.
- **Why the phone**: neither engine tells a hook whether a line was typed or injected, so the code
  must come from somewhere no process on the machine can read.
- **Lower-risk actions** may take `yes <id>` without the code once layers 1 and 2 are in place.

## Sessions on local models

A session on a local model is the same engine pointed at a local server
(`ANTHROPIC_BASE_URL`, or Codex's local providers). The engine runs the commands, so the sandbox,
the permission rules and the hooks apply unchanged; the model server runs no commands.

- The sandbox matters more for them: small local models follow injected instructions more readily.
- Whether an auto-mode classifier reviews actions on a local model is to be verified; if it does
  not, the sandbox is their main protection.
- Sessions started with no tools (`--tools ""`, a chat that only talks) are confined by that alone.

## Measured

Throwaway sessions in an empty folder, nothing saved, existing sessions untouched (Claude Code
2.1.358 with `sandbox.enabled`, `allowUnsandboxedCommands: false`, two allowed hosts, and Edit/Write
deny rules on the transcripts; Codex 0.177.4, `workspace-write`).

| Probe | Claude Code | Codex |
|---|---|---|
| `tmux ls` (the person's terminals) | blocked: *Operation not permitted* | not run (see below) |
| the same with `dangerouslyDisableSandbox: true` | still blocked | — |
| shell write into the transcripts folder | refused by the Edit deny rule | not run |
| Write tool into the transcripts folder | refused by the deny rule | — |
| shell write elsewhere in `~/.claude`, or in `/var/tmp` | read-only file system | not run |
| write in the working folder | allowed | allowed |
| allowed host / other host | 200 / proxy 403 | DNS fails: network off by default |
| ssh to the git host, sandboxed | no DNS: only HTTP goes through the proxy | — |
| ssh, as an excluded command | reaches the host, but the key is unreadable: the credential preset still applies | — |
| git over HTTPS to the allowed host | works through the proxy | — |
| excluded command chained with `; tmux ls` or `&& write outside` | the rest stays sandboxed | — |
| other processes in `/proc` | 4 visible (own pid namespace); `/proc/1/environ` denied | — |
| `sudo -n` on this machine | asks for a password | — |

So for Claude Code: the terminals, the transcripts and the settings were out of reach, and the
model's way out was closed. Push over HTTPS through the proxy needs no exception; push over ssh
needs `~/.ssh` readable even when excluded.

For Codex the run is inconclusive: `codex exec` rejected or skipped the probes that would leave the
folder before any reached the sandbox, and `codex sandbox` crashed with a configuration override.
Measure it again with an interactive session or a fixed `codex sandbox` invocation.

## Open questions

- The managed settings path on Linux, and whether the coordinator can be the one exception there
  without another user or a launch-time override a session could copy.
- Whether raw TCP (databases, caches) and cluster port-forwards can pass the sandbox's proxy. Git over
  ssh cannot (measured); over HTTPS it can.
- Whether Codex runs hooks inside its sandbox, and whether `--yolo` is the same as
  `--dangerously-bypass-approvals-and-sandbox` under `requirements.toml`.
- Whether `!` commands typed by the person run inside Claude Code's sandbox.
- Process environments stay readable between same-user processes (`/proc/<pid>/environ`): tokens
  in a session's environment are visible to the others until layer 2 hides `/proc` or they move.

## Order, when it is built

1. Labelled delivery (1): no sandbox yet, and the largest gain.
2. One sandboxed session, the most self-contained one, for a few days; its exceptions written down.
3. The others, one at a time; then managed settings and `requirements.toml`.
4. The approval service (3).
