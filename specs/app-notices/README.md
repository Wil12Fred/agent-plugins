# Notices inside the app: one standard

Status: proposal <!-- proposal | approved | in progress | done | postponed -->
Source: the owner, 2026-12-16: a notice that says "Answered" never leaves and has no x; "the internal
notifications must be defined and standardised". Proposed by the `ui-review` agent from the source; nothing
was run on a device.

## The rule

**If the screen already shows the result, say nothing.** What is dropped is still said to a screen reader.

| Kind | When | Where | Leaves | Action |
|---|---|---|---|---|
| **Passing** | Done, and this screen does not show it | Floats over the foot of the list; moves nothing | After 6 s, with its x, or for a newer one | One at most; then 10 s |
| **Staying** | It failed, or the person must know | Above the composer; in place of what could not be loaded; beside the field or form that caused it | Its x, its action, or its cause ending. Never by time | One at most |
| **Waiting** (`Need`) | The session waits for a person | Above the composer | When the session goes on. No x | Its form |
| **Busy** (`Blocking`) | Nothing else may be done meanwhile | A shade | When it ends | None |
| **Question** (`confirmed`) | Before what cannot be undone | The platform's dialog | The answer | Yes, Cancel |

`Passing` and `Staying` are new parts of `chat-ui`; the others stay as they are.

## What each choice rests on

- **Nothing said twice**: ISO 9241-110, suitability for the task. Against it: who cannot see does not notice
  a form go, so it is spoken.
- **Leaving by itself is fair** (WCAG 2.2.1) only for what can be found elsewhere; everything else stays. The
  time is the larger of ours and `AccessibilityInfo.getRecommendedTimeoutMillis`, which can answer 0. The
  clock stops while the box is hovered or focused, and while the app is in the background.
- **At the foot, one at a time**: Android's Snackbar. The x is the owner's wish. The top was discarded: it
  pushes the chat, or hides the title.
- **A failure never leaves by itself**: ISO 9241-110, use error robustness. It has a "!" beside its colour
  (WCAG 1.4.1). Its words are never cut.
- Contrast, computed: words 14.05 dark and 17.77 light; a failure's edge 7.79 and 5.41; the action 7.75 and
  5.53. Targets of 48 dp. No animation.

## Cases

- A new Passing replaces the old one, with no queue. A newer Staying replaces the older, but a background
  read never replaces or clears a failure of something the person did, and the same words are not said again.
- With the keyboard open, Passing rides above it; without room it waits, and its clock starts then.
- A Passing ends with its screen; archive and delete are told on the list. What finishes after the person left
  (compacting, starting) is told where they are, with the session's name.
- "Try again" is not offered for what may have been done already, such as sending: the text is given back.
- Successes use the app's own words. The server's are kept for failures, whole.

## Every message

| Now | Becomes |
|---|---|
| Answered. Stopped. Renamed. Set model to … | Dropped, spoken |
| Answered, but not as you chose | Staying; needs a field of its own from the server |
| Not answered; half answered | Staying, in the form; half answered has no x |
| Permission: …; the effort changed | Passing |
| Compacted. | Passing |
| It was not stopped, changed, archived, deleted, compacted … | Staying, saying what was not done |
| It was not renamed | Staying, under the name |
| Sent. Refresh to see the answer. | Dropped while it runs; else Staying, "Sent. No answer yet.", Refresh |
| No answer yet: it is still working. | Staying, "Still working. No answer yet.", Refresh; ends with the answer |
| The message did not get through. | Staying, "Not sent. Your message is back below." and why |
| Could not read the session, the chat, the list, the folders, the models, the skills, the connectors | Staying in place of the content, Try again; at the foot when there is content |
| Archived; Unarchived; Deleted | Passing on the list: "Archived." (Undo), "Back in the list.", "Deleted." |
| Opening the session that waits for you… | Staying, no x; ends when it opens |
| That session is not open any more. | Staying |
| Stopped (a chat, red today) | Passing: "Stopped. Your message is back below." |
| The model failed, and the other ends of a chat's answer | Staying; the text is given back |
| It did not start; it did not answer (Server) | Staying, above the composer; under the fields |
| What runs inside could not be read | Staying in the panel, no x: it is read again by itself |
| At most 10 files; a file not opened; camera or microphone not allowed; recording lost | Staying; the permission ones say where it is allowed |
| A file not sent; a picture or recording not loaded | As now: on the file, in its place |
| The token is wrong; could not reach; the server answered 500 | Staying; "The server failed (500)." |

## First, on the server

Found while reading, confirmed in the source on 2026-12-16; both make a refusal look done:

1. `sessions-api` says that a session was compacted whatever it answered: the command tells it in `response`,
   and the route reads `result`.
2. A refused unarchive comes back as done: it is missing from `DONE`, and its command says no more than words.

## Waiting for the owner

1. Undo after archiving a session that was closed: recommended yes. One that was open would not get its terminal back,
   so there it is not offered.
2. How long a Passing stays: 4, 6 or 10 s. Recommended 6; taste.
3. A failure's words in red, or in the usual colour with a red edge and "!". Recommended the second: long
   sentences read better (14.05 against 6.84).

## Not checked

What TalkBack says, iOS, and the boxes at font scale 2.0. This is no claim of conformance.
