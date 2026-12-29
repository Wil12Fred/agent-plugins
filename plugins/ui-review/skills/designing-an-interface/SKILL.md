---
name: designing-an-interface
description: >
  Use when asked how a screen, a flow or a component should look or behave before it is built or
  rebuilt — a layout, where controls go, a new component, a redesign — and the answer must be a
  proposal with each choice justified by a rule: the course books served over MCP, ISO 9241-110,
  WCAG 2.2, the platform's guidelines and the app's own design guideline. Writes the proposal, and a
  picture when one helps; never the app's code. Do not use to judge a screen that already runs
  (`reviewing-an-interface`), for code structure (`agent-toolkit:design-reviewer`), or to choose
  colours by taste.
---

# Designing an interface

A proposal is worth what it rests on. Each choice in it is a number, a place or a word, with the
rule that chose it; a choice no rule settles is marked **taste** and left to whoever owns the
product.

## 1. The brief

Write down before drawing anything:

- **who** uses it, on what (phone, width, font scale, light and dark), and **the tasks** it serves;
- **what exists**: the app's design guideline (for example a `DESIGN.md`), its tokens (sizes,
  colours, type), its icon set and its shared components. A proposal uses them; a new component is
  proposed only where none fits, and says why;
- **what the owner asked**, in their words. It is a reason too: say where it meets a rule and where
  it breaks one.

## 2. Look it up

Read the rules that apply **now**, from the [course books](../reviewing-an-interface/references/books.md)
first (book, version and locator, never an exercise), then the standards
([ISO 9241-110](../reviewing-an-interface/references/iso-9241-110.md),
[WCAG 2.2 on a phone](../reviewing-an-interface/references/wcag-on-a-phone.md)) and the platform's
guideline. What was recalled and not read is said to be recalled.

## 3. Two options, then one

Sketch at least two that serve the tasks, and keep one. For each, weigh: the space it costs on the
narrowest screen, what moves when content is long or missing, the keyboard, the states (empty,
loading, error, offline, under way), and a reader (TalkBack, VoiceOver): order, names, what is
announced.

Know what only a device shows, and say so rather than promise it: the keyboard and the insets, a
permission dialog taking the app to the background, the audio route and focus, font padding on
Android, the screen reader's order. A web build does not prove them.

## 4. The proposal

> **Proposal**: what, with its numbers in the app's tokens. **Rests on**: the source, located, read
> now or recalled. **Against it**: the cost, whom it bothers. **Discarded**: the other option, and
> why. **Check**: what a test or a look on a device would show — for a layout, the measures an
> end-to-end test can assert (centred within 1 px, nothing overlapping at the narrowest width).

States, sizes at font scale 1.3, light and dark, and the narrowest width are part of it, not
afterthoughts. The floors a size is checked against are in [sizes](references/sizes.md).

## 5. A picture, when it helps

A plain HTML or SVG file next to the proposal, or a private design page in a tool the session has
(for example a claude-artifacts design page). No design tool is needed for this, and none is
installed for it. The picture shows the proposal; it does not replace its reasons.

**Never write the app's code.** The proposal goes to whoever builds it.
