# Slack as the remote control for any engine and model

Status: **proposed, not urgent** (owner, 2026-12-08: "a non-important task for
now"). Nothing is built.

## Why

Remote Control is the vendor's own service: it is disabled when the coding
agent's `ANTHROPIC_BASE_URL` points anywhere else (vendor docs; confirmed by
the owner on 2026-12-08 with a tmux session running a local model through
Ollama). So a session on a local model cannot be reached from the phone that
way. The Slack channel (`slack-bridge`) has no such limit: it only talks to the
session manager, and the session manager does not care which engine or model
runs behind a profile. Making the bridge route to **any** profile makes it the
remote control for every session, local or not.

## What exists to build on

- `slack-bridge`: an `agent_sessions.channels` plugin delivering to `claude`
  workers kept alive in tmux (`[profile.*]`, `[[route]]`, `worker_profile`).
- `app-channel` + `gateway-chat` (specs/app-channel): keyed sessions per end
  user, lifecycle none / live / dormant, resume of an earlier transcript, a
  `converse` runtime method that streams `json.delta` / `text.delta` / `done`
  from any model behind `model-gateway`.
- `claude-sessions` backends `claude-code | ollama | gateway:<profile>` and the
  headless `stream-json` mode.

## Proposal

1. **A route may name any profile whose engine can converse** - `claude`
   (any backend) or `gateway-chat` - not only a tmux `claude` worker.
2. **One session per Slack thread**: the profile is keyed and the key is
   `<channel>:<thread_ts>`; the same live / dormant lifecycle and timers as
   app-channel. A message in a new thread starts a session; a reply in the
   thread continues it; a dormant one resumes on the next reply.
3. **Streamed answers**: post a placeholder, then edit it as `text.delta`
   arrives (rate-limited to the Web API's edit limits), finishing on `done`;
   errors replace the placeholder with the error's message and fix.
4. **Structured answers optional**: a route may give `output_schema`; the
   bridge then renders the validated object with a per-route template instead
   of the raw text.
5. Nothing changes for existing routes and the tmux worker.

## Questions to settle when it is picked up

- Whether keyed Slack sessions and app-channel sessions share one store
  (one lifecycle module) or each channel keeps its own.
- Edit-rate limits and long answers (split into several messages?).
- Who may open a thread session (the route's existing user filters).

## Acceptance (sketch)

A thread in a test channel talks to a `gateway-chat` profile on a local model:
the answer streams into one message, a reply continues the conversation,
`archive_idle_after` makes it dormant, and the next reply resumes it.
