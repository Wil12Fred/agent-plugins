# Sizes a proposal states

A proposal gives its sizes in the app's own tokens, and checks them against the numbers below.
These are the floors; the app's guideline may ask for more.

| What | Number | Rests on |
|---|---|---|
| Something pressed, on the web | at least 24 × 24 CSS px, or spaced so that a 24 px circle on each touches no other | WCAG 2.2, 2.5.8 Target Size (Minimum), AA; its exceptions are spacing, an equivalent control, inline text, a user agent's control and an essential size |
| Something pressed, on Android | at least 48 × 48 dp | Android's accessibility guidance |
| Something drawn smaller than that | its touch area brought up to the floor (`hitSlop` in React Native), and said so in the proposal | the two rows above |

Where a control sits (the action that goes on, Close, a dialog's buttons) is the platform's own
guideline and the app's: read them now, and cite what was read. Do not cite a placement rule from
memory.

## Sources (read on 2026-12-26)

- <https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html>
- <https://support.google.com/accessibility/android/answer/7101858>
