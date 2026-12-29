# slack-app

What people see of the session manager in Slack: each session as a card, answers with their buttons,
the windows and the Home tab. It opens no connection and takes no message:
[`slack-bridge`](../slack-bridge) does, finds this package by the entry point `slack_bridge.apps`, and
draws with it.

```bash
uv tool install 'apps/slack-bridge[agents,app]'
slack-bridge check          # "listeners_registered": 15
```

| | |
|---|---|
| Home | the open sessions as cards, and a new one |
| Messages | the app's private chat with each person: a message opens a session, its thread goes on with it, and what a button of Home answers arrives here |
| on a card or an answer | Continuar, Última, Compact, Clear, Stop, Cerrar, Archivar |

It has no slash command: Slack offers an app's commands in every channel of the workspace, and they
cannot be kept to the app's own tabs.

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
