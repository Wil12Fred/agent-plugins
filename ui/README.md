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

## What moves, and why

Agreed on 2026-12-16, from a proposal of the `ui-review` agent (its skill, section 6, asks for the
reason of each). The parts are `Pulse` and `Dots` in `chat-ui`.

| What | Rests on |
|---|---|
| A light beats on the card of a session at work, and beside its state in the chat | The owner asked to tell it at a glance. Apple's guidelines: an indicator keeps moving so that people know that something goes on, and is shown in a consistent place |
| The word "busy" stays, whole at any letter size | WCAG 1.4.1 and 1.4.4; the light at its dimmest has less contrast than 1.4.11 asks, which the word makes up for |
| "Working" with three dots one after another, and no light in that bubble | The owner's wish and a known chat pattern; two signs of one fact in one bubble were discarded |
| One beat for all, 1.8 s | WCAG 2.3.1 (under three flashes a second); several lights read as one rhythm. The exact time is taste |
| "Moving lights" on the Server screen stops them all, and so does the system's setting for less motion | WCAG 2.2.2: they move for over five seconds beside other content, and are not essential, since the word says it |
| A screen reader hears "Working" and "Finished", and no tick | The intent of WCAG 4.1.3: not to interrupt without need |

Not checked: what TalkBack says, and iOS. This is no claim of conformance.
