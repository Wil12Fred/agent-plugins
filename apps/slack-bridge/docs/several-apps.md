# Several Slack apps

One bridge runs any number of Slack apps, each with its own connection, its own people and its own
destination for what it receives. Without the file below there is one, from the `SLACK_*` variables.

## The three files

| File | Says |
|---|---|
| `~/.config/slackctl/config.toml` | where each app's **tokens** are (`slackctl apps example`) |
| `~/.config/slack-bridge/apps.toml` | **who** may use each app and **where its events go** (`slack-bridge apps example`) |
| the session manager's routes | **which worker** takes a message, for the events that go to `sessions` |

An app has the same name in the first two. `SLACK_BRIDGE_APPS_FILE` names another place for the second.

```toml
[apps.support]
control_channel = "C0123456789"
bot_user_id = "U0123456789"         # slackctl auth.test --app support --as bot
allowed_users = ["U0000000001"]
[apps.support.events]
message = "sessions"

[apps.sales]
control_channel = "C0987654321"
bot_user_id = "U0987654321"
allowed_users = ["*"]
command_prefix = "sales-"
[apps.sales.events]
message = "crm"
reaction_added = "crm"

[destinations.crm]
url = "https://crm.example.com/slack"
secret = "env:CRM_SLACK_SECRET"
```

| Key | |
|---|---|
| `control_channel` | required. Where the app takes instructions and says how it is |
| `bot_user_id` | required. Its own id, so that it never obeys or forwards itself |
| `allowed_users` | who may use it. Unset or empty is **nobody**; `["*"]` is anyone who can write to it |
| `mention_user` | who is mentioned when an answer is ready |
| `surface` | the package that draws it, or `none`. Unset: the only one installed |
| `command_prefix` | `/sales-sessions`. A workspace keeps one command of each name, so two apps with the same package need different ones |
| `workspace_url` | for links; else the routes' or the variable |
| `events` | required. Each kind of event and its destination |

## Destinations

- **`sessions`**: the session manager. Messages only. The app's channel is `slack:<name>`, which is what a
  route's `via` says. With two apps here, **every route needs `via`**: both receive the messages of a
  channel they are both in, and both would answer. An app called `slack` keeps the key `slack`, and what
  was queued for it before the file existed.
- **`none`**: nowhere.
- **An address** of `[destinations]`: an application that receives each event over HTTP.
- **A plugin** under the entry point `slack_bridge.destinations`: an object with `deliver(delivery)`, which
  returns what to answer a message with, or `""`.

Only events of people in `allowed_users` are delivered, and never the app's own posts: a destination that
answers would be answering itself.

### What an address receives

```
POST /slack
X-Slack-Bridge-Timestamp: 1700000000
X-Slack-Bridge-Signature: v0=<hex>

{"app": "sales", "type": "message", "event_id": "Ev…", "event": { …as Slack sent it… }}
```

- **Check the signature** before reading it: HMAC-SHA256, with the shared secret, of
  `v0:<timestamp>:<body>`. It is Slack's own scheme under other header names. Refuse an old timestamp.
- **The same event may come twice**: Slack repeats one it believes lost, and the bridge tries again, twice, after
  no answer, a 5xx or a 429. `event_id` is the same each time. Any other 4xx is not repeated.
- **Answer soon**, with any 2xx. `{"text": "…"}` in answer to a message is posted in its thread, by that app.
- An event that could not be delivered is one line in the log, and is lost.

## Creating an app in Slack

```bash
slack-bridge apps manifest sales --shown-as "Sales" > manifest.json
slackctl apps.manifest.create -F manifest=@manifest.json --confirm-prod-write   # or paste it in Slack's page
```

The manifest is built from what runs: the package's commands, the events of the file, and the scopes of the
methods called. Print it again after changing either, and update the app: Slack says nothing about an event
it was not asked for.

## Checking

| | |
|---|---|
| `slack-bridge check` | everything a start needs, without connecting |
| `slack-bridge apps list --probe` | asks Slack whether each token is accepted, and whether `bot_user_id` is right |
| `--app NAME` | which app `sessions notify`, `replies` and `channel clean` act as |

`serve` refuses to start on a destination or a package that is not installed, a missing token or secret, two
apps with the same command or the same control channel, or a route that does not say which of two apps it
goes through.

All the apps run in one process. One that cannot connect is an error in the log and is tried again, waiting
longer each time up to five minutes, while the others go on. Alone, it ends the service.

## Not done

- It has run with one app against a real workspace; with two, only against a fake Slack.
- An event that no destination took is not kept to be sent later.
- Slack's HTTP events instead of a socket, and a process per app.
