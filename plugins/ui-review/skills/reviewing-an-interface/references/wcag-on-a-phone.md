# WCAG 2.2 on a phone

Further reading (not a step), through any `books` server: book `human-computer-interaction`,
sections `6.1.4` (what is new in WCAG 2.2), `6.2.2` (contrast) and `15.1.2` (target size).

WCAG is written for web content; W3C publishes guidance for applying it to mobile applications. For
a native app, cite a criterion as the yardstick used, not as an obligation, unless a law or a
contract makes it one.

## The numbers

| What | At least | From |
|---|---|---|
| Text on its background | 4.5:1; 3:1 for large text | 1.4.3, AA |
| Controls, their states, meaningful graphics | 3:1 against what is beside them | 1.4.11, AA |
| A target | 24 by 24 CSS px, or spaced so that 24 px circles do not meet | 2.5.8, AA |
| A target on Android | 48 by 48 dp | Android's own guidance, stricter |
| Text enlarged | 200 % without losing content or function | 1.4.4, AA |

Disabled controls are exempt from both contrast rules. A state shown only by dimming still has to be
understood some other way (4.1.2).

## What fails most in apps `[ours]`

- **4.1.2 Name, Role, Value**: an icon button with no label; a toggle that does not say its state.
- **2.5.3 Label in Name**: the spoken name lacks the words on the button, so voice control misses it.
- **4.1.3 Status Messages**: "sent", "saved" or an error appears and a reader is told nothing.
- **1.4.1 Use of Color**: right and wrong, or on and off, told apart by colour alone.
- **2.4.11 Focus Not Obscured**: the field being typed in lies under the keyboard or a fixed bar.
- **2.5.7 Dragging Movements**: a swipe or a drag with no button that does the same.
- **3.2.4 Consistent Identification**: the same action has another name or icon on another screen.
- **3.3.1 and 3.3.4**: the error does not say which item or why; a deletion cannot be undone,
  checked or confirmed.
- **1.4.4 Resize Text**: at 200 % a label is cut, a fixed height hides a line, two controls overlap.

React Native: `accessibilityLabel`, `accessibilityRole`, `accessibilityState` and
`accessibilityLiveRegion` carry these; `hitSlop` enlarges a target without changing its look.

## Sources (read on 2026-12-16)

- <https://www.w3.org/TR/WCAG22/>
- <https://www.w3.org/TR/wcag2mobile-22/>
- <https://developer.android.com/guide/topics/ui/accessibility/apps>
- <https://developer.android.com/develop/ui/compose/accessibility/api-defaults>
- <https://reactnative.dev/docs/accessibility>
