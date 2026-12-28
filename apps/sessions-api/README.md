# sessions-api

What a phone on the home network may ask of the session manager, behind a token of its own: every
session of Claude Code and Codex on this machine, a message to one, and chats that only talk. The
apps in [`ui/`](../../ui) are its client. It imports none of our packages but `chat-files`: the session
manager is run as a command, and the application channel is asked over HTTP.

**It keeps no conversation.** What was said is in Claude Code's and Codex's own transcripts, read
through `agent-sessions`; only files attached to messages are kept, for 30 days. A chat is a session like
any other: the worker in [`workers/chat`](../../workers/chat) declares it, the channel answers it, and
the list says which rows are chats (`chat`: the key to write to). A local model remembers nothing
between messages, so its conversation is read back and sent along.

```bash
SESSIONS_API_TOKEN=<a secret the app sends> \
SESSIONS_API_CHANNEL_URL=http://127.0.0.1:4150 \
SESSIONS_API_CHANNEL_KEY=<app-channel's key> \
sessions-api --host :: --port 8771
```

`SESSIONS_API_CLIENT` (unset: every session) is the name it asks the session manager with: only the
projects its setting `projects` gives that name exist then (`agent-sessions sessions --as`).
`SESSIONS_API_PROFILE` (default `chat`) is the channel profile it serves.

| Route | Forwards to `app-channel` |
|---|---|
| `GET /health` | nothing: `{"ok": true}`, no token |
| `GET /v1/models` | `GET /v1/apps/<profile>/models` |
| `GET /v1/chats` | `GET /v1/apps/<profile>/sessions` |
| `POST /v1/chats/<key>/messages` | `POST .../sessions/<key>/messages`, the event stream as it comes |
| `DELETE /v1/chats/<key>` | `DELETE .../sessions/<key>` |
| `GET /v1/sessions` | `agent-sessions --json sessions list`: every Claude Code and Codex session on the machine, without its process id |
| `GET /v1/sessions/<sid>/history` | `agent-sessions --json sessions history <sid> --limit 200`: what was said, oldest first |
| `GET /v1/sessions/<sid>/inside[/<id>]` | `agent-sessions --json sessions inside <sid> [<id>]`: the subagents it runs and the commands it left in the background; with an id, the steps of one or the end of what it printed |
| `POST /v1/sessions/<sid>/stop` | `agent-sessions --json sessions stop <sid>`: ends what it is doing; `409` with the reason when there is nothing to stop |
| `POST /v1/sessions/<sid>/close` | `agent-sessions --json sessions close <sid>`: ends its program; its terminal and what was said stay, and a message resumes it. `409 refused` with why when it is still open afterwards |
| `POST /v1/sessions/<sid>/open` | `agent-sessions --json sessions open <sid>`: a closed session again in a terminal on this machine, its engine's own; `result` says where. `409 refused` with why: open already, not found, or no terminal to open it in |
| `GET /v1/sessions/<sid>/activity` | `agent-sessions --json sessions watch <sid>` as an event stream: an `activity` event (`{running, since, steps}`) at each change, pings between, 30 minutes at most; it stops when the app goes away |
| `GET /v1/sessions/events` | every session as it changes, as an event stream: `event: session` with `{change, sid, engine, row}` (`row` as `GET /v1/sessions` gives it; `null`: no longer listed), each with an `id`; `change: resync` first and whenever some may have been missed, when the list is read again. One `agent-sessions --json sessions events` for every listener, started with the first and stopped with the last; `Last-Event-ID` gives what came after it while it is kept (the last 500); pings between |
| `POST /v1/sessions/<sid>/answer` | `{"id", "answers": [{"choices", "text"}]}`: `agent-sessions --json sessions answer <sid>`, given on its input: answers the form it has open (`needs.form` of its activity). `409 refused` with why, or `409 half_answered` when it must be finished in its terminal |
| `POST /v1/sessions/<sid>/permission` | `{"id", "allow"}`: `agent-sessions --json sessions approve <sid> --id <id> --allow|--deny`: allows this once, or refuses, the call an open Claude session asks permission for (`needs.permission: {id, tool, text}` of its activity and its row). `409 refused` with why: the prompt is gone or changed, or its terminal does not show it as it was measured |
| `POST /v1/sessions/<sid>/mode` | `{"mode"}`, one of `manual`, `acceptEdits`, `plan`, `auto`: `agent-sessions --json sessions mode <sid> <mode>`; `409 not_changed` with why. A session is never put in `dontAsk` or `bypassPermissions` from here |
| `?close=1` on archive and delete | closes the session first when it is `open` in a terminal; without it an open one is `409 refused`, with why |
| `PUT /v1/sessions/<sid>/name` | `{"name"}`: `agent-sessions --json sessions rename`, in Claude Code or Codex too; `409 not_renamed` with why when it is refused |
| `GET /v1/folders` | `agent-sessions --json sessions folders`: where a session may be started, the folders Claude Code or Codex was told to trust |
| `POST /v1/sessions` | `{"engine", "cwd", "text", "model"?}`: starts one in a trusted folder (`403 not_trusted` for any other); `202 {"id"}` |
| `POST /v1/files?name=<its name>` | keeps the file sent as the body (200 MB at most); `201 {"id", "name", "type", "size", "seconds", "said", "note"}`. A video also gets still frames (ffmpeg), a recording its words when a transcriber is set |
| `POST /v1/hear` | a spoken turn sent as the body (25 MB at most, an `audio/*` a phone or browser records): `{"text"}`, `""` when nothing was said. Nothing of it is kept. `501 no_ear` with no transcriber, `502 not_heard` when it failed, `400 bad_sound` for what is no recording |
| `DELETE /v1/files/<id>` | deletes it; every file goes after 30 days |
| `"files": [ids]` in a message or a start | a session is told each file's path; a chat gets a text's words and the pictures, or `400` when its model cannot see them |
| `"model"` in a message to a session | `agent-sessions sessions send --model`: what a closed one goes on with |
| `GET /v1/session-models?engine=&cwd=` | `agent-sessions --json sessions models`: `{"default", "models": [{"id", "label"}]}`, the local ones included |
| `GET /v1/skills?engine=&cwd=` | `agent-sessions --json sessions skills`: what a session there can be asked for by name |
| `GET /v1/connectors?engine=&cwd=` | the account's connectors and whether sessions in that trusted folder load them. Listing opens the project's own settings to every service for some seconds |
| `PUT /v1/connectors?engine=claude&cwd=` | `{"url", "on"}`: switches one for that folder; sessions already open do not change |
| `GET /v1/limits` | `{"limits": [{"sensor", "engine", "window", "percent", "resets_at", "at", "state"}], "now"}`: `plan-limits --json list`, each window of each plan as its program says it when asked, a reset one with no percent; `now` is the server's clock, which the times are of. `501 not_set` when no command is set, `502 limits_failed` |
| `POST /v1/speech` | `{"text", "lang"?}`, `lang` `en` or `es`: the parts an answer is read aloud in, `{"parts": [{"id", "text", "lang"}]}`: about a paragraph each, no code, a link by its words, a formula in words by `mathspeech` (`O(n)` is "big O of n"; a code span only when it is wholly one), each paragraph's language unless one is given. `501 no_voice` when no voice is set |
| `GET /v1/speech/<id>` | a part's sound, as WAV: made now by the voice, one at a time, unless it is kept (300 MB at most, the oldest go first). `404` for a part not asked for since the server started, `502 voice_failed` with why |
| `GET /v1/starts/<id>` | how that goes: `{state: sending\|done\|failed, sid, result}` |

Optional: `SESSIONS_API_FILES` (default `~/.local/state/sessions-api/files`);
`SESSIONS_API_TRANSCRIBE_COMMAND`, run with a recording's path, which prints what is said in it (`uv run --script
<this folder>/transcribe.py` does it on this machine, with no service);
`SESSIONS_API_LIMITS_COMMAND`, `plan-limits` of this repository (without it, `501`);
`SESSIONS_API_SPEECH_COMMAND`, a voice called as `bookkit audio` calls one: `--lang en|es --out FILE.wav`, the
words on its input (none is named here; without one nothing is read aloud);
`SESSIONS_API_CONNECTORS_COMMAND`, the `session_loads.py` of agent-plugins' skill
`choosing-connectors-and-apps` (without it, `501`).

`SESSIONS_API_SESSIONS_COMMAND`
(default `agent-sessions`) names the command; give a full path when the server runs under systemd,
and a `PATH` with `claude` and `codex` on it, or the live sessions are missing from the list. A
command that takes over 60 s answers `504`; an unknown session `404`.

Every route but `/health` needs `Authorization: Bearer <SESSIONS_API_TOKEN>`.
