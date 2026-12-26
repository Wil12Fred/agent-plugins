---
name: measuring-a-page
description: >
  Use when an automated browser run has to produce a number or a record you will trust — when
  a page counts as loaded (load, DOMContentLoaded, network idle, an element), why a fixed
  sleep gives a wrong answer, capturing the network log of one click or navigation, taking
  comparable screenshots at a fixed viewport, recording a trace, or choosing between Selenium,
  Playwright and raw CDP because the higher-level API hides what you need. Do not use for the
  protocol mechanics themselves (see cdp-primitives), for a CAPTCHA or bot check in the run
  (see captcha-and-bot-checks-in-tests), for lab or field performance scoring tools, or for
  load testing.
---

# Measuring a page

Lines marked **[ours]** are engineering advice, not the vendor's statement.

## Wait for a signal, never for a time

- A sleep is a guess about the machine it runs on. Playwright marks `waitForTimeout`
  discouraged: tests that wait for time are inherently flaky; wait for network events or
  elements instead. Selenium calls sleep the first thing people reach for and says it fails
  when it does not sleep long enough. [ours] A sleep long enough to pass is also long enough
  to hide a regression: both errors look like a result.
- **Pick the signal that matches the question.** `DOMContentLoaded` or `load` answers "did
  the document load"; an element or a specific response answers "did the feature work".
  Playwright's `networkidle` (no connections for 500 ms) is marked **discouraged** for tests.
  [ours] A page with polling, analytics or a socket never goes idle, or goes idle by luck.
- Selenium's `pageLoadStrategy`: `normal` waits for `readyState` `complete` (the default),
  `eager` for `interactive`, `none` for nothing. Do not mix implicit and explicit waits;
  Selenium says the wait times become unpredictable.
- Raw CDP: enable `Page` and lifecycle events **before** `Page.navigate`, then wait for the
  event for the same `frameId` and `loaderId` the navigate call returned. [ours] An event from
  the previous document satisfies a naive wait.

Wait semantics per tool: [`references/waiting.md`](references/waiting.md).

## The network log of one action

- [ours] Start listening, perform the action, wait for its signal, stop. Everything in the
  window is attributable; everything outside it is noise from the previous step.
- [ours] Record per `requestId`: method, URL, status, `fromDiskCache`/`fromServiceWorker`,
  start and finish timestamps, encoded bytes, failure text. A cached response is not a
  network fetch and must not be counted as one.
- HTTP 404 and 503 are **successful** requests to Playwright (`requestfinished`, not
  `requestfailed`). [ours] Same in CDP: `loadingFailed` means the transport failed; read the
  status from `responseReceived`.
- [ours] Disable the cache (`Network.setCacheDisabled`) when the question is "cold"; leave it
  on and say so when the question is "repeat visit". An unstated cache state makes two runs
  incomparable.

## Screenshots you can compare

- [ours] Fix the viewport and scale factor (`Emulation.setDeviceMetricsOverride`, or the
  tool's viewport option) before navigating, not before the screenshot: layout depends on it.
- Playwright's screenshot option `animations: "disabled"` fast-forwards finite animations and
  resets infinite ones. CDP `Page.captureScreenshot` takes a `clip` region and, experimental,
  `captureBeyondViewport`.

## Traces

`Tracing.start` / `Tracing.end`; data arrives as `dataCollected` events or a stream, then
`tracingComplete` with `dataLossOccurred`. [ours] If that flag is true, the trace is not a
measurement; shorten the window or raise the buffer and rerun.

## Which tool exposes what

- **Playwright** gives request and response events, `request.timing()` (resource timing,
  `-1` when unavailable), `waitForResponse`, and `newCDPSession` for raw CDP on Chromium only.
- **Selenium** offers basic CDP commands on Chrome and Edge as a temporary measure while it
  moves to WebDriver BiDi; CDP functionality there depends on the browser version.
- **Raw CDP** gives every field (initiator, `encodedDataLength`, cache flags, lifecycle
  events), with no compatibility promise.
- [ours] Write the test in the highest-level tool that exposes the number; drop to a CDP
  session only for the field it hides, and pin the browser when you do.

Tool facts: [`references/tools.md`](references/tools.md).

## Further reading

Book `software-engineering`, section `12.5.5` (end-to-end tests that wait for signals), through any `books` server. Not needed to follow this skill.
