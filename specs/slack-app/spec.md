# Several Slack apps on one bridge, and the app as a package of its own

Status: in progress <!-- proposal | approved | in progress | done | postponed -->
Source: the owner, 2026-12-13

## Why

`slack-bridge` is three things in one: the connection, the translation to the session manager, and
what people see (buttons, commands, windows, Home). So there can be one app only, and changing how it
looks means touching the service that answers in other people's channels.

## Scope

- In: several apps at once, each with its own socket and its own destination for what it receives; the
  app as a package; its manifest.
- Out: new buttons or commands; a process per app; Slack's HTTP events instead of sockets.

## The levels

```
slack-app      what people see: buttons, commands, windows, Home, manifest
slack-bridge   runs each app's socket, hands its messages to a destination, carries answers back
slackctl       every call to Slack, and each app's tokens
```

A socket belongs to an app: it is opened with that app's token and brings all its events, and Slack
shares them out when two processes open it. So there is one connection per app, all in the bridge's
process. The bridge finds the apps as plugins and imports none of them.

## Behaviour

### Added

- A file naming the apps the bridge runs. The tokens are those of the `slackctl` app of that name:

  ```toml
  # $XDG_CONFIG_HOME/slack-bridge/apps.toml
  [apps.support]
  surface = "slack-app"         # what people see in it; none: messages only
  [apps.support.events]
  message = "sessions"          # where its messages go

  [apps.sales.events]
  message = "sessions"
  ```

- Destinations: `sessions` (the session manager, whose routes choose the worker), `none`, an address of
  an application (`[destinations.<name>]` with a `url`), and any installed as a plugin. The app says
  **which destination**, for each kind of event; which worker stays in the routes.
- Each app is a channel of the session manager by its own key (`slack:support`). Who may use it and its
  control channel are written with it (`allowed_users`, `control_channel`); a route picks one with `via`.
- `slack-app manifest --name NAME` prints the app's manifest: scopes, commands and events.

### Modified

- The surface. Before: inside `slack-bridge`. After: the package `slack-app`, same buttons and texts.
- A lost connection. Before: there is one, and the service is down. After: that app is reported by
  `health` and retried, and the others go on.

### Removed

- Nothing. Without `apps.toml` there is one app, `slack`, with today's variables.

## Acceptance criteria

- **AC-1** WHEN two apps are configured THEN each has its own socket and receives its own messages
- **AC-2** WHEN an app's message is answered THEN the answer is posted by that app, never by another
- **AC-3** WHEN an app names a destination THEN its messages go there, and only there
- **AC-4** (proposed) WHEN there is no `apps.toml` THEN every Slack call is the same as today: the parity
  suite passes with no new exception
- **AC-5** (proposed) WHEN one app's token is refused THEN the others keep working and `health` names it
- **AC-6** WHEN a route's channel could be answered by two apps THEN the start is refused, naming both,
  unless `via` says which one
- **AC-10** WHEN an app names nobody in `allowed_users` THEN nobody may use it, and `"*"` is everybody
- **AC-11** (proposed) WHEN an event goes to an address THEN it is signed, and is told apart if it comes twice
- **AC-7** (proposed) WHEN a destination or a surface is not installed THEN the start is refused, naming it
- **AC-8** (proposed) WHEN `slack-app` is imported by `slack-bridge`, or the reverse outside the published
  contract, THEN `make layers` fails
- **AC-9** (proposed) WHEN the manifest lacks a scope, command or event the code uses THEN a test fails

## Rules it touches

| Rule | Respected, or exception and why |
|---|---|
| What each package may import (`make layers`) | respected: `slack-app` uses the bridge's contract and `slackctl`; the bridge finds it by entry point |
| Refuse rather than guess | respected: an app with no destination is refused, not sent to `sessions` |
| No names in the repository | respected: the manifest takes the app's name as an argument |

## Steps

Each one lands on its own and leaves the service working.

1. ~~The bridge calls Slack through `slackctl`.~~ Done, 2026-12-13. What Bolt hands its buttons and commands
   is still Bolt's own client; it went in step 2.
2. ~~`slack-app`: the surface moves out, nothing visible changes.~~ Done, 2026-12-13. Every call to Slack goes
   through `slackctl`; Bolt only receives.
3. Several apps: `apps.toml`, the keys, the destinations.
4. The manifest.

## Assumptions and open questions

- Assumption: one process. A process per app can come later without changing the configuration.

## Clarifications

- 2026-12-13, the owner: the apps share a workspace; each has its own list of people; messages can go
  somewhere other than the session manager. All of it is configuration.

## Evidence

| Criterion | Test | Evidence, with its commit |
|---|---|---|
| AC-1 to AC-9 | none yet | none yet |
