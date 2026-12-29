# ui

What people see of the session manager, on a phone or in a browser. TypeScript: not members of the uv
workspace, and checked by `make ui-check`.

| Folder | What |
|---|---|
| [`chat-ui`](chat-ui) | the parts of a chat any app can use: the whole screen, messages, their pictures and recordings, formulas, the composer, files and voice notes, voice mode, the stream of an answer. Source only, linked as `file:`; it knows no app |
| [`sessions`](sessions) | the Sessions app (Expo: Android and web), client of [`apps/sessions-api`](../apps/sessions-api) |

How both apps on chat-ui look and behave (tokens, components to reuse, icons, placement, images, review):
[`DESIGN.md`](DESIGN.md).

The top bar is shared: `chat-ui`'s `AppBar` owns the title, optional Back, beside slot, trailing
actions and optional `below` slot. `titleLines` requests the title's line count (default 1), while
font scale above `MOST_SCALE` permits two lines; `besideDrops` (default true) moves `beside` below
the title row above that scale (`dropAbove`, default `MOST_SCALE`) or below 320 dp. `AppBarButton` gives every icon action a 48-point
target, a spoken label, a pressed state and an optional `focusRef`. Sessions uses it on the chats
list and every child screen; the list's plan-limit boxes use the beside slot and AppBar moves them
to their own row when they no longer fit.

```
phone / browser ──token──► sessions-api ──► agent-sessions (a command)       every session
                                       └──► app-channel (HTTP, loopback)     chats that only talk
```

## The Sessions app

- **One list.** Every session of Claude Code and Codex, whoever started it, newest first, narrowed by
  application, project and agent, several at once. Which application a session is of is what its worker
  declares (`app` in its profile): none is named here.
- **In the bar, the plan's limits**: after the title "Chats", before + and ⋮, boxes drawn like
  StudyTutor's practice cells, how much of each plan is used (the most used window), Claude's edged in
  its brick red and ChatGPT's in black or white by the theme; each at least 60 wide, all as wide as each
  other. A dash while the server is first asked, none when it shows none, a tap opens the limits. Above
  the largest letters they grow to (`MOST_SCALE`) AppBar moves them to a leading row under the title,
  where the title gets room for a second line. What a box is called holds its word: ChatGPT, not Codex. The
  server asks Claude Code for them, some 4 s, and nothing keeps them.
- **Under the filter, one control** the whole width, "87 closed | 5 active", that shows only those. A
  search or the archived list says its count there instead.
- **A stop is drawn on what it stopped**: Claude Code writes "[Request interrupted by user…]" down as the
  person's message; the app draws no bubble for it, and marks the message before it "Interrupted".
- **Voice mode in a session** (the + menu): chat-ui's `VoiceBar` takes the composer's place. Each turn is
  heard by the server (`POST /v1/hear`, nothing kept) and shown to check before it goes ("Check before
  sending" starts on: a session acts on what it is told), then sent as a reply, and the answer is read aloud
  by the server's voice. While the session is at work a spoken turn is refused rather than queued. End brings
  the composer back with whatever was being checked.
  An active one is open, needs somebody, has a draft or was opened since the app started; a search looks
  through them all. The archived ones are in the filters, under Status.
- Each message says its time, and the day stands once over the first message said in it ("Today", "Yesterday",
  "Tuesday", "Tue, Dec 9"). One whose program gives no time says none. 12 or 24 hours is by the device's
  language and region; Android's own 24-hour switch is not read.
- What **another agent** wrote to a session stands apart from the person's words and from the answers, under
  "From" and its name; a long one shows its beginning and "Show all". That a session it waited for is idle is
  one line. The reports of a session's own subagents are not in the chat: they are its work, and "Agents and
  commands" lists them. Its row in the list says what of them still runs, as its screen does ("↳ Running: 4
  subagents · 3 commands"), also when its turn is over and it is shown idle.
- A message sent with pictures from somewhere else (pasted in a terminal, sent from the web) says how many, under
  its words; one that was only pictures is there too. They are not shown yet.
- What is written and not sent waits in its session, with the files the server has, for as long as the app runs.
- **Nothing of a conversation is kept on the device**: only the server's address and its token, in the
  keystore. What was said is read from the programs' own transcripts each time.
- A **session** works in a folder one of the programs was told to trust; a **chat** only talks, in an
  empty folder of its own ([`workers/chat`](../workers/chat)).
- An action that cannot be undone asks first, one thing is done at a time, and an open session is said
  to be closed before it is archived or deleted.
- **A permission it asks**, in a Claude session open in a terminal, is shown with what it would do, and
  answered from here: *Allow once* or *Deny*, the two answers every such prompt has; the others ("and don't
  ask again") are given in its terminal. While it asks, what is written waits in line and goes once it is
  answered: typed in at once, it would be the answer.
- **A menu open in its terminal** is named so, and not as a question to look for: Claude Code says only that one
  is open (`dialog open`), never what it is, and its terminal may show none; *Esc* there closes it. What is
  written meanwhile waits for it.
- **Close session**, in the menu of one open in a terminal and at rest, ends its program and keeps the rest: it
  stays on the screen, and the next message resumes it. Resumed, Claude Code does not keep the permission mode
  it had (measured on 2026-12-19: Plan and Accept edits went on in the computer's default), which is said before.
- **Open in terminal**, in the menu of a closed session of Claude Code's, opens it again in a terminal on the
  server (tmux unless the machine says otherwise), on the model it ran on, and says where. One open already is
  refused with why. Codex sessions have no such command, so the option does not appear for them.
- **The plan's limit** of a chat's engine is beside its menu. A Codex chat shows its week, then its 5 hours
  ("45% wk · 12% 5h", each in its own colour); a Claude chat its week ("45% wk"), or the 5 hours from 90 % on
  ("92% 5h"), as Claude Code gives only the week on the plan measured. Grey, amber from 70 %, red from 90 %, the icon full at red. A window that reset since it was
  read is a dash, never its old number; a reading older than 30 min (5 h) or 6 h (week) is dimmed. Tapped, every
  window of both plans: used, when it resets, how old. Nothing when the server shows none.
- **Under an answer**, *Copy* puts what it says, as written, with its marks, on the clipboard, and *Play* reads it
  aloud with the server's voice (`SESSIONS_API_SPEECH_COMMAND`): part by part, the first heard while the next is
  made, the one after asked for ahead. No code is read. A server with no voice says so under the answer.
- **While a session works**, the button is a red Stop with the box empty and Send as soon as something is
  written, never both. Asking nothing, what is written goes into the work at once, as typed in its terminal
  (the owner, 2026-12-26: in the terminal one asks while it works). It is queued instead while it asks a
  permission or a question (it would be the answer), while this screen's own message is on its way, and once
  the line was paused by Stop: the button then says Queue. What is queued waits in the app, drawn with a dashed border under the work, and goes by
  itself, in order, once the session is idle, while the app is open, whatever screen is in front. The first can
  be given into the work, which goes on (*Send now*), or after stopping it (*Stop & send*); any can be taken
  back to the box, and the list says
  "2 queued" on the session's card. Stopping by hand pauses the line until *Resume*; one that fails holds the
  rest until *Retry*. A message typed into a terminal at work would be answered after the work, or in the
  middle of it: that is why it waits here, the same for Claude Code and Codex. Measured on 2026-12-24: typed
  with Enter while at work, Claude Code 2.1.358 takes it at its next step, about 2 s later, with no way to take
  it back; Codex 0.177.4 gives it into the turn (Enter), or keeps it for after the turn (Tab), and gives the
  last one back with shift+←. *Send now* is the Enter of both; what waits for the end of the work waits here.
- New messages: they come by themselves while a session works; pulling up at the end looks for more,
  and so does *Refresh* in the menu.
- The list follows the sessions by itself (`GET /v1/sessions/events`), whatever screen is in front: a row
  changes, comes or goes as the server hears it, and it is as it is when one comes back to it. Read again
  whole only when the server says changes may have been missed, and every 30 s while the stream is down.

## Sizes

`chat-ui`'s theme names every size: `SPACE` (2, 4, 8, 12, 16, 24), `RADIUS` (8, 12, a pill), `TOUCH` (48 drawn, or
36 with `COMPACT_SLOP` of `hitSlop`), and `LINE`, the letter size and line height of text inside a sized
control. A height is its text and padding added up, never a number written by hand; a figure none of these
is, is a sum of them said where it is. Text in a sized control takes `TIGHT_TEXT` (on Android, font padding
otherwise sets it low) and grows no more than `MOST_SCALE`. The list's limit boxes and closed/active control
are made this way; `TYPE` names the app-bar title (20/26 bold at a root, 17/22 semibold beside Back),
and `APP_BAR_HEIGHT` is `TOUCH.min + SPACE.s`. AppBar's `below` slot sits under its row(s), above the
hairline; its heading is aria level 1 at a root and 2 beside Back. The rest of the app moves to it one
screen at a time.

## Using `chat-ui` in another app

Link the folder into the app's `node_modules` as `chat-ui`, and let Metro watch it and find React in the
app's own modules (see [`sessions/metro.config.js`](sessions/metro.config.js)). Wrap the app in
`ChatTheme`, with chat-ui's palette or the app's own built on it (`createTheme` does it, with the choice of
System, Light or Dark; see [DESIGN.md](DESIGN.md) §1). `chat-ui/src/attachments` is imported by its path: it is the part on the phone's pickers and
microphone, and needs `expo-audio`, `expo-document-picker` and `expo-image-picker`. Where files go, and
with what key, is the app's (`FileDoor`); `apps/chat-files` is the server's side. Files chosen together go one after the other.
One that did not reach the server is sent again by itself, three times in all, 1.5 s apart; what the server
refused is not. One that never went says so, with its tries, and has *Retry*.

### Voice mode

Talk with the chat hands-free: `useVoice` listens, finds where the person stops, has the words written
down, checks or sends them, reads the answer aloud sentence by sentence as it comes, lets the person speak
over it (the web only, with echo cancellation), and listens again. `VoiceBar` takes the composer's place:
Done, Stop, Mute and Unmute, Resume after a hold (the screen left, 2 minutes of silence, another sound),
End, and "Check before sending". It knows no app. The app gives:

- `api: VoiceApi`, the server's side: `hear(clip)` gives `{ text, extra? }` and throws `{ code, message }`
  (`nothing_heard`, or `{ text: "" }`, listens again; any other code, as `no_ear`, `not_heard` or
  `bad_sound`, puts it on hold); `parts(sentence)` the ids of its sound,
  `source(id)` where each is, `warm()` (optional) loads the ear while the person speaks. What `extra` holds is
  the app's: `send` gets it with those words, also when they are sent again after a failure.
- `options: { endSilenceMs, checkByDefault, holdUnderWords?, showHearRest?, holdOnSound?, scrollIntoView?, vad? }`;
  short turns use a default floor of two words, and the other options default to today's behaviour;
  `texts: VoiceTexts`, every word shown or said, in the
  app's language (`VOICE_ENGLISH` to start from); `announce`, how the app tells a screen reader;
  `readCheck` and `keepCheck`, where "Check before sending" is kept.
- `send(text, meta)`, which sends the words and calls `voice.loop.answer(soFar, done)` as the reply comes.

The microphone's whole clip, sent to `hear` when the turn ends, is the default `Ear`. An app that hears a
turn another way (a stream while the person speaks) gives `ear: { start, level, end, drop }` instead, and
the loop does not change. It needs `expo-audio`.

### When it was said

`<Theirs time={saidAt(at, "theirs")} />` and `<Mine time={saidAt(at, "mine")} />` put the time as the last line of
the answer, at its start, and of the person's bubble; `<Conversation before={(item, index) => beginsDay(items.slice(0, index), item.at) ? <Day at={item.at} /> : null} />`
the day over its first message. Both are optional: without them nothing is drawn. Give a message on its way
the device's time, so that its height does not change when the server's comes.

### Copy and Play under an answer

`<Theirs text={text} tools listen={{ parts: (text) => …, source: (id) => ({ uri, headers }) }} />` draws both;
without `listen` only *Copy*. `parts` asks the server for the parts it reads the answer in, `source` says
where each one's sound is. One sound of the chat at a time: it silences a recording, and the next silences it.

### Pictures and recordings of an answer

```tsx
<ChatMedia resolve={resolve}>                    // once, at the root, beside ChatTheme
<Theirs text={text} media={[{ kind: "image", url, alt, width, height, credit }, { kind: "audio", url, alt, seconds }]} />
```

- **Nothing is fetched from an address the app did not accept.** `resolve(url)` gives `{ uri, headers }`, or
  null to refuse; without `ChatMedia` everything is refused, and the `alt` is shown. Compare the parsed
  origin, attach a token only to your own, and serve media without redirects: one is refused when there
  are headers, except by a phone's sound player, which follows it and sends them again.
- `![alt](url)` alone on its line of Markdown is drawn the same way; among words it is its `alt`.
- `width` and `height` give the proportions, so that the chat does not jump: without them the place is 4:3.
- A recording is asked for when it is first played; one plays at a time. A picture with
  headers is fetched once and kept in memory only.
- `words` on a recording is its transcript, closed until it is asked for; `alt` is its short name.
- `stopSound()` silences whatever plays or is about to: call it when the chat is left.
- `<Conversation startOfLong>`: an answer taller than the screen is followed, while it streams, only until
  its first line reaches the top; it stays there when the answer ends. A scroll by hand ends that.
- An app that draws its own bubble uses `<MediaList media={media} under />` in it; `under` leaves room below words.
- Both need `expo-audio`, `expo-image` and `react-native-safe-area-context` in the app.

The Sessions app has no `ChatMedia` yet: its server has no route that serves a file, so a picture in an
answer reads there "Image not shown:" and its `alt`.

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
| "Moving lights" on the Settings screen (⋮ on the list) stops them all, and so does the system's setting for less motion | WCAG 2.2.2: they move for over five seconds beside other content, and are not essential, since the word says it |
| A screen reader hears "Working" and "Finished", and no tick | The intent of WCAG 4.1.3: not to interrupt without need |

Not checked: what TalkBack says, and iOS. This is no claim of conformance.

An answer (`Theirs`) is no bubble: it takes the whole width, with nothing behind it, and only what the
person wrote is held in one, on their side; a message from another session keeps its bubble, which says
whose it is. The owner's wish (2026-12-24), as the vendor's own app draws it. `Working` has its line
fold its steps away and bring them back, as a curtain: folded, it shows the newest step and how many
there are. It opens unfolded.
