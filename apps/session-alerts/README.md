# session-alerts

Tells a person, once, that a session waits for them: a permission, a question, a dialog.

```bash
session-alerts serve      # looks every few seconds; for a service
session-alerts status     # who waits now, and whether a push can arrive; sends nothing
session-alerts test --link 'sessions://a/b'   # one push, to see what a tap on it opens
```

It runs a command that lists the sessions (`SESSION_ALERTS_COMMAND`) and reads the `needs` of each
row. Where a push goes is [`notifiers`](../notifiers): `SESSION_ALERTS_NOTIFIER` is `kdeconnect`,
`command` or `none`, and unset is refused.

- **Once.** A wait is a session and the moment it began. A restart does not tell it again.
- **Not at once.** `SESSION_ALERTS_SETTLE_SECONDS` (20) lets whoever is at the keyboard answer first.
- **Nothing lost.** What cannot be sent is tried at each look, while it is still needed.
- **No content.** A push has the session's name and the kind of need. What is asked may be a command,
  and a push shows on a locked screen.
- **What a tap opens.** `SESSION_ALERTS_LINK`, with `{name}`, `{need}` and `{sid}`. Any address an app
  on the phone declares. The Sessions app takes `sessions://{name}/{need}?s={sid}`. KDE Connect shows
  the link in place of the text, so the link has to be readable; without one it shows the text, and a
  tap opens KDE Connect. It reaches a phone on the same network only.

Not told: a session that ended, and one of a program that cannot say that it waits.
