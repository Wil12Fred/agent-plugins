# slackctl: what the other two Slack levels need

Status: approved <!-- proposal | approved | in progress | done | postponed -->
Source: the owner, 2026-12-13

## Why

Slack will have three levels: `slackctl` (the API), `slack-bridge` (the gateway, for several apps) and
the app (what people see). Only the first may talk to Slack, and today it serves one app, cannot use
the tokens that open a socket or edit a manifest, and loses results in two cases.

## Scope

- In: the two faults, several apps, the missing tokens, the useful commands.
- Out: the socket itself and any change to `slack-bridge`; both come next.

## Behaviour

### Added

- Named apps, each with its own tokens; `--app NAME`.
- The app-level and configuration tokens.
- `thread`, `download`, `find-user`, `find-channel`, `dm`, `purge`, `apps list`, `apps example`.
- Over MCP, reading only: a thread, a person, a channel.

### Modified

- A write refused by a rate limit. Before: it fails. After: it waits and is sent, since Slack did not do it.
- A listing cut at the page limit. Before: it looks whole. After: it says so and where to go on.
- A listing whose first page is empty. Before: later results may be lost. After: every list is joined.

## Acceptance criteria

- **AC-1** WHEN a listing is cut THEN the answer says it and gives the next cursor
- **AC-2** WHEN the first page is empty THEN the later pages' results are there
- **AC-3** WHEN an app is named and lacks the token THEN it is an error, never another app's token
- **AC-4** (proposed) WHEN a token is written in the configuration file THEN it is refused, not shown
- **AC-5** (proposed) WHEN a write gets no answer THEN it is not repeated
- **AC-6** (proposed) WHEN a file is served outside Slack THEN the token is not sent there
- **AC-7** (proposed) WHEN a name matches several people THEN `dm` sends nothing and lists them
- **AC-8** (proposed) WHEN a channel is purged THEN only this app's and this person's messages go, and
  only if their number is the one the rehearsal gave

## Rules it touches

| Rule | Respected, or exception and why |
|---|---|
| Refuse rather than guess | respected: no default app unless the file names one |
| No names in the repository | respected: placeholder names only |
