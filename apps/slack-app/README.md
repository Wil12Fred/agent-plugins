# slack-app

What people see of the session manager in Slack: each session as a card, answers with their buttons,
the slash commands, the windows and the Home tab. It opens no connection and takes no message:
[`slack-bridge`](../slack-bridge) does, finds this package by the entry point `slack_bridge.apps`, and
draws with it.

```bash
uv tool install 'apps/slack-bridge[agents,app]'
slack-bridge check          # "listeners_registered": 18
```

| | |
|---|---|
| `/sessions [live\|all] [text]` | the sessions as cards; `health` and `help` too |
| `/process <session> <instruction>` | an instruction to a session |
| `/new [model] <prompt>` | a new session |
| on a card or an answer | Continuar, Última, Compact, Clear, Stop, Cerrar, Archivar |
| Home | the same list, always there |

Who may press a button, where an answer goes and what a session is belong to the bridge and the session
manager: this package asks them through `slackbridge.surface.Surface`, and calls Slack only with its
`slack(method, …)`.

## Another app

Any package may be the face of a Slack app. It offers, under `slack_bridge.apps`, an object with:

| | |
|---|---|
| `key` | its name |
| `commands` | each slash command, without `/`: what it does and how it is used |
| `home` | whether it draws the Home tab |
| `register(bolt, surface)` | attach its handlers to the Bolt app; start nothing |
| `answer(session, text)` | a session's answer as Block Kit |

The manifest (`slack-bridge apps manifest`) is made from `commands` and `home`. A command is registered
with `surface.command(name)`, which adds the app's prefix: a workspace keeps one of each name.

With one installed, the bridge uses it. With several, `SLACK_SURFACE` names one; `none` is an app with
no face, which takes messages and answers in plain text.

## Development

```bash
cd apps/slack-app
uv sync && uv run pytest                  # 39 offline, over slackbridge.testing's fake Slack
uv run ruff check src tests && uv run mypy src
```

That nothing people see changed when it left `slack-bridge` is checked there, by `tests/parity`.
