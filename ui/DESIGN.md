# How the apps look and behave

The one guideline for what people see in the apps built on [`chat-ui`](chat-ui): the Sessions app
([`sessions`](sessions)) and StudyTutor (`packages/studytutor-app` in its own repository, which points
here). A rule here holds in both. Where an app needs something of its own, it says so in its README, and
it is still written in the terms below. Drafted 2026-12-26 from the two apps as they are, Material 3,
Apple's HIG and WCAG 2.2 (sources at the end). It is a draft until both apps' sessions agree to it.

## 1. Where the values live

- **Sizes**: [`chat-ui/src/theme.tsx`](chat-ui/src/theme.tsx) is the only source: `SPACE`, `RADIUS`,
  `TOUCH`, `COMPACT_SLOP`, `LINE`, `TIGHT_TEXT`, `MOST_SCALE`. The rules for using them are in
  [README "Sizes"](README.md#sizes) and are not repeated here: in short, a size is never a number written
  by hand, but a sum of tokens, explained where it is used.
- **Colours**: [`chat-ui/src/palette.ts`](chat-ui/src/palette.ts) is the one palette both apps paint
  with, by meaning, never by value: StudyTutor's, light and dark, a superset of the ten `ChatColors`
  (`text`, `muted`, `card`, `sunken`, `border`, `accent`, `onAccent`, `danger`, `mine`, `onMine`), which
  are the palette's own colours under a second name. Every pair it draws is in `CONTRAST_PAIRS`, checked
  in both schemes by `chat-ui/src/__tests__/palette.test.ts`. An app adds only what is its own on top,
  and checks its own pairs with `failingPairs` too: StudyTutor its mastery bands and lesson states and
  react-navigation's theme (`src/theme/palette.ts`), Sessions its engines' edges `claude` and `codex`
  (`src/palette.ts`). What the person wrote is solid `accent` with `onAccent` text (`mine`, `onMine`);
  what sits inside that bubble is in `onMine`, never a colour meant for a card. StudyTutor's role-play scene bubbles are the one exception: they carry verdict colours and a reading highlight tuned for a pale bubble, so the learner's line there is a tint with an accent edge, a name and an avatar. Words that warn are
  `warnText`; `warn` is a stroke. The choice of System, Light or Dark is `createTheme` (`appearance.tsx`):
  it hands the palette to `ChatTheme` and gives `useTheme` and `useStyles`; the app says where the
  choice is kept, if anywhere. A chat-ui part paints only the ten. Nowhere else in an app is a hex value
  or colour name written.
- **Type**: the system font. Text inside a sized control takes a `LINE` step, which is where the letter
  sizes are named. Text that flows, outside a sized control, is not capped and follows the user's font
  size. `MOST_SCALE` applies only in a sized control.
- **App bar**: both apps use `chat-ui`'s `AppBar`. A root title starts at `SPACE.l`, defaults to one
  line with ellipsis and uses `TYPE.title`; `titleLines` may request more, and above `MOST_SCALE` the
  title may use two lines so large text is not cut away. With `back` it follows the 48-point Back
  button and uses `TYPE.heading`. `beside` is for compact status content before trailing actions;
  with `besideDrops` (default true), it moves to a leading-aligned row below the title when the font
  scale is above `dropAbove` (default `MOST_SCALE`; StudyTutor passes 1.29 to drop at 1.3, its course
  pill being wider) or the window is narrower than 320 dp. `below` is a slot under the bar's
  row(s), above the hairline. On the web, the title is aria level 1 at a root and 2 beside Back.
  `AppBarButton` uses an Icon in a `TOUCH.min` square, `text` colour, `sunken` while pressed, a
  required spoken label, 0.55 opacity when disabled and an optional `focusRef` to its Pressable. The
  bar is at least `APP_BAR_HEIGHT` (`TOUCH.min + SPACE.s`) and ends in a hairline `border` rule.

What the apps still disagree on, to be moved one screen at a time (not all at once):

| Thing | Sessions | StudyTutor | Converge on |
|---|---|---|---|
| Sizes | tokens (the plan's limits line over the search, the closed/active control) and hand-written figures elsewhere | hand-written figures (kit `button` 48 tall, radius 8, padding 10/14) | the `theme.tsx` tokens |
| App bar | Sessions' local header and buttons | app-owned header | one `AppBar` and `AppBarButton` in chat-ui |
| Button | its own Pressables per screen | `ui/kit` `Button` (filled or ghost, optional icon, `right`) | one shared `Button` in chat-ui, not built yet |
| Checkbox | `Form.tsx` draws the Icon's `box` / `boxChecked` and `radio` / `radioOn` | `ui/select` `SelectControl`, drawn (kit `Check` uses it) | the drawn one, or the Icon's `box` / `boxChecked` |
| Field | its own | kit `Field` | one shared field, not built yet |
| Chips with ✕ | Icon `close` | none | Icon `close` |

## 2. Components to reuse

Before drawing anything, use what exists: chat-ui's `Composer`, `Conversation`, `Mine`, `Theirs`,
`Notice`, `Working`, `Standing`, `Media`, `VoiceBar`, `AnswerTools`, `Icon`; and in StudyTutor, `ui/kit`
(`Button`, `Check`, `Field`, `Say`, `Loading`) and `ui/select` (`OptionRow`, `SelectControl`,
`BottomSheet`). A screen that draws its own button, checkbox or close mark when one of these exists is a
finding in review (ui-review: "the app's own conventions"). A part that both apps need goes into chat-ui,
and is agreed with the other app's session first (`make ui-check` here, `make app-check` in StudyTutor).

## 3. Icons

- **One set**: chat-ui's [`Icon`](chat-ui/src/Icon.tsx). It is drawn from SVG strokes through
  `expo-image`, in the text's colour unless given another: 24-unit box, one stroke width, round ends, no
  fill. There is no icon font, no image file and no `react-native-svg`. Do not add a second icon set or
  component.
- **A new icon** is one entry in `STROKES`, in the same style (a few hundred bytes). Keep it simple: a
  stroke in `<path>`, `<rect>` or `<circle>`. Look at it on iOS as well: expo-image draws SVG through
  its own renderer there, and Expo warns that some arc commands can come out wrong.
- **No emoji as a UI icon.** 🎤 📎 📖 ✋ and the like are drawn differently by each maker, in colour,
  beside text that is not, and a screen reader says their name ("microphone"). Emoji are content only: in
  what a person or a model wrote.
- **No text mark as a control's icon.** ✕ ☐ ☑ ◉ ○ ▶ ⏭ ⏮ ■ ● change size and shape with the font, and
  Android draws several of them as emoji. Use the Icon (`close`, `box`/`boxChecked`, `play`, `pause`,
  `next`, `previous`, `stop`, `record`…). A status mark that sits in running text beside its word (✓
  Right, a lesson's ○ ◐ ✓ ↻) may stay a character, asked for in text form with U+FE0E. Markdown task
  boxes and mathematical symbols are content and stay as they are.
- **An icon says nothing to a screen reader.** The Icon is hidden from it. A button with an icon has a
  word beside it, or an `accessibilityLabel` that names the action (WCAG 1.1.1, 4.1.2), and the label
  contains the visible word (2.5.3). The icon stands at least 3:1 against what is behind it (1.4.11):
  `text`, `muted`, `accent` and `onAccent` on their own grounds do.
- **The same meaning gets the same icon everywhere**: `voice` (waveform) for voice mode and for what was
  spoken, `mic` for recording a voice note and for unmuting, `micOff` for muting, `close` to close or
  remove, `file` for an attached file, `book` for a book's place, `hand` for what a session waits for, and
  a step's state as `running` (an open ring), `check` (done), `fail` (a ring with a cross) and `dash`
  (stopped): told apart by shape, not colour alone (WCAG 1.4.1), so `close` and `play` are not reused for them.

## 4. Placement

The platforms agree, so both apps do this on Android, iOS and the web:

- **The action that goes on is trailing (on the right).** Send, Next, Continue, Check, Done, a sheet's
  confirming action: at the trailing end of their row, or of the screen. Going back is leading (on the
  left): Back, Previous. Material puts the FAB and a top bar's actions at the trailing end, and Apple
  puts "a primary action like Done" on the trailing side.
- **The composer**: + (attach, and what else can go with a message) is leading. Then the field, then
  at the trailing end the microphone, and Send last. While an answer comes in, Stop takes Send's place,
  never both at once. Common messaging apps place them so. Voice mode's own
  button (Talk, the waveform) is trailing as well, beside the composer or inside it before Send.
- **Voice mode per place**: an app tunes the bar with `VoiceOptions`, never with its own props on
  `VoiceBar`: `holdUnderWords` (0 lets one-word answers through, as a spoken exam needs),
  `showHearRest`, `holdOnSound` (false closes the microphone while another sound plays instead of
  holding) and `scrollIntoView`. Each defaults to the chat's behaviour; the evaluator's first words use
  `VoiceLoop.speak`.
- **Close** of a sheet, a dialog or a full-screen viewer is the top trailing corner, an Icon `close`
  with "Close" as its name.
- **Dialogs**: the buttons are in one row at the trailing end. The dismissive one (Cancel, Keep) is
  first, and the confirming one (Remove, Leave, Send) is last, at the trailing edge. Material calls this
  end-aligned buttons, with the dismissive one directly left of the confirming one. Apple puts the
  default button on the trailing side and Cancel on the leading side. A destructive action that cannot be
  undone asks first, and its button is in `danger`.
- **Touch**: everything pressed is at least `TOUCH.min`, or `TOUCH.compact` with `COMPACT_SLOP`
  (Android 48 dp, Apple 44 pt, WCAG 2.5.8 at least 24 px).

## 5. Images

- **Vector first.** An icon or a drawing is a `STROKES` entry or an SVG, never a PNG or a JPEG. A
  figure in a book is SVG when its source is.
- **Raster only for photographs and for what the platform demands**: the app icon, the adaptive icon
  layers, the splash and the favicon, which Expo takes as PNG. Keep them to the size the store asks for,
  and compress them losslessly.
- **A photograph** is WebP (expo-image reads it on Android, iOS and the web), sized for the screen it is
  shown on, never larger.
- What is weighed: the web export (`dist/`) and the APK. A change that adds a picture says how much it
  adds.

## 6. How a change is reviewed

1. It follows this guideline, or says here why not (amend this file in the same change).
2. Unit tests and types: `make ui-check` here, `make app-check` in StudyTutor, for any chat-ui change.
3. **ui-review**: `ui-review:interface-reviewer` walks the changed screens on the headless web build
   (Chromium, `--mute-audio`, 412×915, light and dark), and on an emulator when it touches native
   behaviour. It checks ISO 9241-110, WCAG 2.2 A/AA on a phone, the platform's numbers and these
   conventions. Blocking findings are fixed before merge.
4. A chat-ui change is agreed with the other app's session, which runs its own e2e tests before main.

## Sources (read 2026-12-26)

- Material Symbols (Apache 2.0, 24 px preferred): https://developers.google.com/fonts/docs/material_symbols
- FAB at the bottom right: https://developer.android.com/develop/ui/compose/components/fab ; top bar actions: https://developer.android.com/design/ui/mobile/guides/layout-and-content/layout-and-nav-patterns
- Dialog buttons end-aligned: https://raw.githubusercontent.com/material-components/material-components-android/master/docs/components/Dialog.md ; dismissive left of confirming: https://m2.material.io/components/dialogs
- 48 dp touch target: https://support.google.com/accessibility/android/answer/7101858
- Apple alerts (default trailing, Cancel leading): https://developer.apple.com/design/human-interface-guidelines/alerts ; toolbars (primary action trailing): https://developer.apple.com/design/human-interface-guidelines/toolbars ; 44 pt: https://developer.apple.com/design/human-interface-guidelines/buttons
- WCAG 2.2: target size https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html ; non-text contrast https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html ; name, role, value https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html ; label in name https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html
- Expo: `@expo/vector-icons` not recommended https://docs.expo.dev/guides/icons/ ; expo-image formats and SVG on iOS https://docs.expo.dev/versions/latest/sdk/image/ ; SVG for icons https://web.dev/learn/design/icons
- Icon packages were considered and not taken: each would bring react-native-svg and a package, and Metro does not tree-shake an import of the whole set. If a drawing is copied from a permissively licensed set into `STROKES`, its licence notice goes with it.
