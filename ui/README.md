# ui

What people see of the session manager, on a phone or in a browser. TypeScript: not members of the uv
workspace, and checked by `make ui-check`.

| Folder | What |
|---|---|
| [`chat-ui`](chat-ui) | the parts of a chat any app can use: the whole screen, messages, formulas, the composer, files and voice notes, the stream of an answer. Source only, linked as `file:`; it knows no app |
| [`sessions`](sessions) | the Sessions app (Expo: Android and web), client of [`apps/sessions-api`](../apps/sessions-api) |

```
phone / browser ──token──► sessions-api ──► agent-sessions (a command)       every session
                                       └──► app-channel (HTTP, loopback)     chats that only talk
```

## The Sessions app

- **One list.** Every session of Claude Code and Codex, whoever started it, newest first, narrowed by
  application, project and agent, several at once. Which application a session is of is what its worker
  declares (`app` in its profile): none is named here.
- **Nothing of a conversation is kept on the device**: only the server's address and its token, in the
  keystore. What was said is read from the programs' own transcripts each time.
- A **session** works in a folder one of the programs was told to trust; a **chat** only talks, in an
  empty folder of its own ([`workers/chat`](../workers/chat)).
- An action that cannot be undone asks first, one thing is done at a time, and an open session is said
  to be closed before it is archived or deleted.
- New messages: they come by themselves while a session works; pulling up at the end looks for more,
  and so does *Refresh* in the menu.

## Using `chat-ui` in another app

Link the folder into the app's `node_modules` as `chat-ui`, and let Metro watch it and find React in the
app's own modules (see [`sessions/metro.config.js`](sessions/metro.config.js)). Wrap the app in
`ChatTheme`. `chat-ui/src/attachments` is imported by its path: it is the part on the phone's pickers and
microphone, and needs `expo-audio`, `expo-document-picker` and `expo-image-picker`. Where files go, and
with what key, is the app's (`FileDoor`); `apps/chat-files` is the server's side.

A change there is a change in every app that uses it.

## Commands

```bash
make ui-check      # types and unit tests (needs `npm ci` in ui/sessions once)
make ui-e2e        # the web build in a browser, against the real sessions-api and scripted programs
make ui-android    # the release APK, in ui/sessions/android/app/build/outputs/apk/release
make ui-install DEVICE=<serial>   # on that device, and checked to be there
```

`make ui-android` builds for `arm64-v8a`, the phones' own processor; an emulator on a PC needs
`ABI=x86_64`. It generates the Android project the first time and after `app.json` changes (`expo prebuild`); it needs
`ANDROID_HOME` and `JAVA_HOME`, and signs with the debug key: it is for installing by hand.
