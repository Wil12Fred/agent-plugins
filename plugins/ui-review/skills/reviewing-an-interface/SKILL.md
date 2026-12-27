---
name: reviewing-an-interface
description: >
  Use when asked to review a screen, an app or a component for usability, accessibility or
  consistency, or before shipping a change people will see — checks it, running, against the seven
  interaction principles of ISO 9241-110:2020, WCAG 2.2 A and AA as they apply to a phone, the
  platform's own numbers, and the app's own conventions, and ranks what it finds; or when a choice of
  design needs a proposal with its justification. Do not use for
  code structure (`agent-toolkit:design-reviewer`), for timing one page
  (`browser-automation:measuring-a-page`), or as a certificate of conformance to any standard.
---

# Reviewing an interface

A review is of **the thing running**. Source says what was meant; a label cut to "Larg…", a button
under the keyboard and a list that jumps are only seen by looking.

## 1. Say what is under review

Write down: the app and its version, device or emulator, screen size and density, font scale, light
or dark, who the user is, and the **tasks** they come to do. Findings are judged against a task, not
against taste. Anything not observed goes under *Not reviewed*; silence reads as "fine".

Observe on an emulator, a test account or a browser profile. Never on a person's own phone, and
never send, delete or pay for real while looking.

## 2. Walk the tasks

For each task, do it, and keep one screenshot per state:

- empty, loading, full, very long content, error, offline, and while something is under way;
- keyboard open; back; the same action tapped twice; leaving half-way and returning;
- font scale 1.3 and 2.0, dark and light, the narrowest width supported.

A state you could not reach is a line in *Not reviewed*, with why.

## 3. Measure what can be measured

Opinion about size or contrast is worthless when a number exists. On Android:

```bash
adb -s <emulator> exec-out uiautomator dump /dev/tty > screen.xml
python3 scripts/ui_dump_check.py screen.xml --density "$(adb -s <emulator> shell wm density | grep -o '[0-9]*$')"
python3 scripts/ui_dump_check.py --contrast '#9aa0a6' '#1e2022'
```

It lists what can be pressed and is under 48 dp, or has no name, or shares its name with another.
It reads boxes, not touch areas: a control with extra touch area around it (`hitSlop`) is reported
though it may pass, so read the source before calling it a defect. On the web, run axe and use the
browser's own accessibility tree.

A clean run proves only those rules. Reading order, wording and sense need a person or a reader.

## 4. Check against the references

| Source | What it settles |
|---|---|
| [The course books](references/books.md), over MCP | the rule and its explanation, cited by book, version and locator; never an exercise |
| [ISO 9241-110 principles](references/iso-9241-110.md) | whether the dialogue serves the task: seven questions |
| [WCAG 2.2 on a phone](references/wcag-on-a-phone.md) | the numbers and the criteria that fail most often |
| The app's own conventions | the same thing looks, is called and behaves the same everywhere; its design guideline (a `DESIGN.md`) when it has one |

**The app's conventions come before taste.** Find its shared components first. A screen that draws
its own button, chat or header where a shared one exists is a finding by itself: it is how two
screens that should agree start to differ.

## 5. Write findings

One problem each, worst first:

> **[severity] What happens** — screen, state. *Evidence*: screenshot or measure. *Rule*: one
> principle or criterion by name. *Who it stops, doing what.* *Smallest fix*, and where
> (`file:line`) if the source was read.

Severity on Nielsen's scale: **4** catastrophe, fix before release; **3** major; **2** minor;
**1** cosmetic. It weighs how often it happens, how hard it is to get past, and whether it keeps
bothering.

- **No rule, no finding.** "I would have done it differently" is a suggestion: put it apart, at
  most three.
- **Never write "complies with ISO 9241" or "WCAG AA".** Conformance needs every criterion, on
  every screen. Write which were checked, on which screens, and what was found.
- A missing screenshot or number means the finding is a guess: say so, or drop it.
- Say what works, in a line or two, so that a fix does not undo it.

## 6. Propose with a reason

Asked how something should look or behave, rather than what is wrong, answer with one proposal and
**what it rests on**. The strongest that applies, named so that somebody can look it up:

1. a standard's criterion or principle (WCAG 2.2, ISO 9241);
2. the platform's own guideline (Material Design, Apple's Human Interface Guidelines);
3. an agreement this project wrote down, or the component it already uses for the same thing;
4. a known pattern, with a product or a published study that shows it.

Write each as:

> **Proposal**: what, with its numbers. **Rests on**: which of the four, the source, and whether it was
> read now or recalled. **Against it**: the cost, or whom it bothers. **Discarded**: the alternative,
> and why. **Check**: what would show that it works.

- The source must say what is claimed of it. A criterion that only *permits* a thing is not a reason
  to do it: say "allowed by", and give the reason apart.
- With none of the four it is **taste**: say so, and let whoever owns the product choose.
- What the owner asked for is a reason too. Say where it meets a rule and where it breaks one; it is
  theirs to decide, and a rule broken on purpose is written down with the reason.
