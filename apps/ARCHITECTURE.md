# Products and ports

Every package here is a **product on its own**: a library, a CLI and a configuration,
installable and useful without the others. Together they form one system, joined only by
entry points. Nothing imports a sibling it could discover.

```
 faces         slack-app (buttons, commands, Home)
                    │ slack_bridge.apps
 channels      slack-bridge (CLI slack-bridge) · app-channel (CLI app-channel, HTTP)
                    │ agent_sessions.channels       (app-channel: the routes file's keyed profiles)
 agent-sessions routes · queue · ledger · dispatch           (CLI agent-sessions)
                    │ agent_sessions.engines      │ agent_sessions.workers
 engines       claude-sessions · codex-sessions · gateway-chat (a client of model-gateway)
                    │
 terminals     tmux · konsole · vscode                       (CLI terminals)
 opscore       errors, output, config, guard
```

## Allowed imports

| Package | May import (of ours) | Must never name |
|---|---|---|
| `terminals` | `opscore` | an agent, a channel |
| `claude-sessions`, `codex-sessions` | `opscore`, `terminals` | each other, a channel, the session manager |
| `agent-sessions` | `opscore` | any engine, worker, channel or terminal |
| `slack-bridge` (configuration product `slack-channel`) | `opscore`, `agent-sessions`, `slackctl` | any engine, worker or terminal, the app that draws it |
| `slack-app` (what people see in Slack) | `opscore`, `slack-bridge` | any engine, worker or terminal |
| `slackctl` (the Slack Web API, every method) | `opscore` | an agent, a terminal, the session manager |
| `gitlabctl` (the GitLab REST API v4, every operation) | `opscore` | an agent, a channel, a terminal, the session manager |
| `totalpass`, `transbank-sandbox`, `mercadopago-sandbox` | `opscore` | each other, an agent, a channel, the session manager |
| `app-channel` (CLI `app-channel`) | `opscore`, `agent-sessions` | any engine (`gateway-chat` included), worker or terminal, another channel, the model gateway |
| `gateway-chat` (engine `gateway-chat`, keyed sessions only) | `opscore` | an agent or provider, a channel, the session manager |
| `model-gateway` (CLI `model-gateway`) | `opscore` | a provider, an agent, a channel, the session manager |
| `anthropic-models`, `ollama-models`, `openai-models` | `opscore`, `model-gateway` | another provider, a channel, the session manager |
| `bookkit` (CLI `bookkit`; books, not sessions) | `opscore`, `mathspeech` | an agent, a channel, the session manager |
| `mathspeech` (a formula said in words) | nothing | an agent, a channel, the session manager |
| `review-monitor` (a GitLab review requested in a Slack thread) | `opscore`, `slackctl` | an agent, a terminal, the session manager |
| `chat-files` (what is attached to a message) | nothing | an agent, a channel, the session manager |
| `sessions-api` (what a phone may ask of the session manager, over HTTP) | `chat-files`, `mathspeech`; the session manager is run as a command and the application channel asked over HTTP | another channel |
| `notifiers` (where a message to a person goes; KDE Connect) | `opscore` | an agent, a channel, the session manager |
| `session-alerts` (tells a person that a session waits) | `opscore`, `notifiers`; the session manager is run as a command | an agent, a channel |
| `device-watch` (a device an agent needs; adb) | `opscore`, `notifiers` | an agent, a channel, the session manager |

The model gateway is a second, separate system: `model-gateway` finds its backends and
translators by the entry points `model_gateway.backends` and `model_gateway.translators`
(ports in `model_gateway.ports`), and `claude-sessions` reaches it only over HTTP, through a
`gateway:<profile>` backend that sets a child's environment (`specs/model-gateway`).
`gateway-chat` is the other bridge: an engine of the session manager that is a client of
contract v1 (`POST /v1/chat`), for keyed sessions (`specs/app-channel`). `opscore.jsonschema`
and `opscore.sse` are shared by both systems: one validator, one event framing.

"Name" covers imports, environment variables, config paths, row values and messages. An
engine plugin satisfies the session manager's port **structurally**: it imports nothing from it. The
exceptions are the `legacy.py` modules, which read names from before the split, and
`apps/tests/test_layers.py` lists each with its reason.

**Sentences.** A package speaks English. One a person may read carries a code and its
parameters (`opscore.said`), its translations sit in the package's `messages` module, and a
plugin offers them as `texts = {language: {code: template}}`. The session manager renders them in its
`language`, and `[messages]` replaces any. Nothing matches on the English.

## Ports (declared in `agent_sessions.ports`, as `typing.Protocol` + frozen dataclasses)

Plugin objects are found by entry point. One that fails to load is logged and skipped.

### `agent_sessions.engines` — an agent you can talk to

`key`, `label` (badge text, e.g. `"🔵 Claude"`), `order`, `wake_word`; `resolve`,
`find_token`, `last_response`, `live_pid`, `dispatch(sid, instruction, *, wait, fork,
suffix)`, `rows(...)`, `interrupt(pid)`, `close(pid)`, `archive(sid)`, `start(prompt, cwd, *,
model, terminal, suffix)`, `healthy()`, `requirements() -> list[dict]` (program, level,
satisfied, purpose, install). Optional, read when present: `lookup_error(sid)`, `models`,
`headless` (with `start(terminal="headless")`), `remote_status(names)`, `status_label(row)`,
`texts`.

### `agent_sessions.workers` — a named session kept alive to receive work

```python
class WorkerRuntime(Protocol):
    key: str                                   # e.g. "claude"
    def parse(self, raw: Mapping[str, Any], where: str) -> tuple[Any, list[str]]: ...
        # its own route keys -> an opaque immutable spec, and warnings; raises ConfigError
    def keys(self) -> frozenset[str]: ...      # the route keys it understands
    def summary(self, spec: Any) -> dict[str, Any]: ...
    def same(self, one: Any, other: Any) -> bool: ...       # may two routes share it?
    def deliver(self, spec: Any, record: Record, prompt: str, *, recent: bool) -> Outcome: ...
    def ensure(self, spec: Any, record: Record, *, recent: bool) -> Outcome: ...
    def inspect(self, spec: Any, record: Record) -> Outcome: ...   # decides, changes nothing
    def restart(self, spec: Any, record: Record, *, wait: float) -> Outcome: ...
    def doctor(self, specs: Sequence[Any]) -> dict[str, Any]: ...
    def owns(self, record: Record, sid: str) -> bool: ...   # never archive a worker's session

Record = Mapping[str, Any]          # opaque to the session manager, persisted per worker name

@dataclass(frozen=True)
class Outcome:
    action: str                     # inject | launch | relaunch | wake | new | busy | conflict | error | idle
    reason: str = ""
    record: Record | None = None    # store this when not None
    launched: bool = False          # start the "recently launched" grace
    warnings: tuple[str, ...] = ()
    advice: str = ""                # what the operator should do; a conflict stays queued
    steps: tuple[str, ...] = ()
    @property
    def ok(self) -> bool: return self.action not in ("conflict", "error")
    @property
    def delivered(self) -> bool: return self.ok and self.action not in ("busy", "idle")
```

### `agent_sessions.channels` — a conversation service

```python
@dataclass(frozen=True)
class Attachment:  name: str; path: Path | None; problem: str = ""
@dataclass(frozen=True)
class Message:
    channel: str; id: str; thread: str          # thread == id for a top-level message
    author: str; text: str
    kind: str = "person"                        # person | self | tool | system
    trusted: bool = False                       # author may drive sessions
    thread_hint: str = ""                       # text of our own posts in that thread
    thread_owned: bool = False                  # we started that thread
    email: bool = False; reply_count: int = 0
    attachments: tuple[Attachment, ...] = ()    # fetched lazily via Channel.fetch

class Channel(Protocol):
    key: str
    def post(self, channel, text, *, thread="", session="", preview="") -> str: ...
    def edit(self, channel: str, message: str, text: str, *, session: str = "") -> None: ...
    def delete(self, channel: str, message: str) -> None: ...
    def mark_working(self, channel: str, thread: str) -> None: ...
    def link(self, channel: str, message: str, thread: str = "") -> str: ...
    def mention(self, user: str) -> str: ...
    def history(self, channel: str, since: float) -> list[Message]: ...
    def context(self, message, *, owner_only=False) -> Message: ...  # its thread, read
    def fetch(self, message: Message) -> Message: ...        # with attachments on disk
    def serve(self, handler: Callable[[Message], None]) -> None: ...
```

Optional: a worker runtime's `forward_hint`, `restartable(spec)`, `session_of(spec, record)`,
`texts`, `converse(spec, record, exchange, emit) -> Answer` (one message of a keyed session,
answered with an object for the exchange's schema; `Exchange` and `Answer` in
`agent_sessions.ports`), `switch(spec, record, transcript, home)` (an earlier conversation of
the same key made current again); a channel's `bind(core)`, called once when a core is built.

A **keyed profile** (`keyed = true`, `agent_sessions.keyed`) is a pool of sessions named
`<profile>-<key>`, one per key a channel gives, at most `instances` live (the others
dormant: no process, resumable); it requires
`output_schema`, `archive_offline_after`, `archive_idle_after` (no built-in values), an engine
with `converse`, and `terminal = "headless"` when its engine has terminals. No route names it,
the service never starts it, `workers start` refuses it. `app-channel` serves them over HTTP;
it is not an `agent_sessions.channels` plugin, since it has no threads to post to.

`agent_sessions.conversation.handle(message, channel, core)` is the whole policy — guards, routes,
threads, new sessions — and is tested with a fake channel and fake engines only. A channel
adds its own surface (Slack's buttons, slash commands, home tab) by calling `agent_sessions.sessions`.

## Configuration

Each product reads, highest first: command-line option → environment → its TOML file →
documented default. File: `$XDG_CONFIG_HOME/<product>/config.toml`, or the path in
`<PRODUCT>_CONFIG`. Unknown keys warn; a bad value is an error naming the file and key.
`<cli> config show` prints the resolved values **with the source of each**, secrets redacted;
`<cli> config example` prints a commented template. The loader is `opscore.config`.

Every old name keeps working: the previous environment variables are aliases (listed by
`config show` as `deprecated: use X`), the `slackbridge` command (an alias of `slack-bridge` for
one release) and its options, the MCP server name and the `routes.toml` location are unchanged,
and the state files are read where they are.

## Every CLI

`--json` at the root with exactly one envelope, `--quiet`, `config show|example`, write
commands behind `opscore.guard` (dry run, `--confirm-prod-write`), exit codes from `opscore`.

## Done means

1. Each package installs alone in a clean venv and its CLI does its job there (tested by
   `tests/test_standalone.py`, marked `integration`).
2. `agent-sessions` starts with no engine, worker or channel installed and says so.
3. A fake channel receives a message and gets the answer, with no `slack_sdk` importable.
4. `apps/tests/test_layers.py` enforces the table above over source text, with a control.
5. `apps/slack-bridge/tests/parity` runs the code from before the split and this one over the
   same corpus; every difference is listed with its reason.
6. `make check` green; `namegate` clean.
