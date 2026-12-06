---
name: cdp-primitives
description: >
  Use when driving Chrome or Chromium directly over the DevTools Protocol — starting it with
  `--remote-debugging-port` and a dedicated `--user-data-dir`, reading `/json/version` and
  `/json/list`, opening a WebSocket to a page or the browser target, or sending Page
  (navigate, screenshot), Runtime (evaluate), Network (enable, request and response events,
  response bodies) and Emulation (viewport, user agent) commands, including pairing a request
  with its response. Do not use for deciding when a page is "ready" or what to measure (see
  measuring-a-page), for CAPTCHA or bot checks (see captcha-and-bot-checks-in-tests), for
  Firefox or Safari, or for one project's test suite.
---

# DevTools Protocol primitives

Lines marked **[ours]** are engineering advice, not the vendor's statement.

## Before writing a client

- CDP is **not a supported public API** and promises no backwards compatibility; Chrome points
  third-party automation at Puppeteer, ChromeDriver or its agent tooling instead.
  [ours] Use raw CDP when you need something those hide (see measuring-a-page), pin the
  browser build, and read the schema it serves at `/json/protocol` rather than a blog post.
- Since **Chrome 136** the debugging switches are ignored against the default profile
  directory: pass `--user-data-dir=<a fresh dir>` too. The reason is cookie theft by
  infostealers; a non-default directory uses a different encryption key. Chrome for Testing
  keeps the old behaviour and is the build recommended for automation.
- [ours] A fresh profile is also the right test fixture: no extensions, no signed-in
  account, no cache from yesterday.

```
chrome --remote-debugging-port=9222 --user-data-dir="$(mktemp -d)" about:blank
```

`--remote-debugging-port=0` picks a free port and writes it, with the browser target path, to
stderr and to `DevToolsActivePort` in the profile directory. [ours] Prefer that to a fixed
port when several runs share a machine.

## Finding and attaching to a target

`GET /json/version` gives the browser-level `webSocketDebuggerUrl`; `GET /json/list` gives
page targets, each with its own `webSocketDebuggerUrl`. Connect a WebSocket to one.
[ours] Send `{"id": n, "method": "...", "params": {...}}` and match replies by `id`; events
have `method` and no `id`. `PUT /json/new?<url>` opens a tab and **refuses GET** (405).

- From the browser socket, `Target.attachToTarget` with `flatten: true` returns a `sessionId`
  that you then put on every command for that page.
- Several clients may attach at once; a closed or crashed target sends `Inspector.detached`.
  [ours] Treat that event as the end of the run, not as a retryable glitch.

Endpoint and target facts: [`references/endpoints.md`](references/endpoints.md).

## The commands a script needs

- **Enable before you listen.** `Network.enable` and `Page.enable` start event delivery.
  [ours] Do not count on events from before the call: enable, then navigate.
- **A `requestId` names a network request, not each HTTP exchange inside it.** A redirect is
  reported on `requestWillBeSent` with `redirectResponse` filled in. Pair
  `requestWillBeSent` → `responseReceived` → `loadingFinished` (or `loadingFailed`) by
  `requestId`; [ours] key a dict on it and never pair by URL.
- **Ask for the body after `loadingFinished`**, with `Network.getResponseBody`; it returns
  `base64Encoded`, so decode when true. [ours] Bodies are held in a bounded buffer: fetch the
  ones you need promptly, or the call fails for an evicted entry.
- `Runtime.evaluate` returns a remote object unless `returnByValue: true`; a thrown exception
  comes back as `exceptionDetails`, **not** as a protocol error. [ours] Check that field on
  every call, or a failing expression reads as an empty result.
- `Emulation.setDeviceMetricsOverride` (width, height, deviceScaleFactor, mobile) and
  `Emulation.setUserAgentOverride` (client hints only when `userAgentMetadata` is set).

Command and event fields: [`references/domains.md`](references/domains.md).

## Who can reach the port

The protocol assumes a **trusted** client and exposes high-privilege capabilities; attackers
use remote debugging to read cookies. Chrome checks the `Host` header (an IP or `localhost`),
refuses WebSocket handshakes from a web page origin unless `--remote-allow-origins` allows it,
and sends no CORS headers. None of that stops a process that can open the port.

- [ours] Anyone who reaches the port controls the browser and every session in its profile.
  Keep it on the loopback interface, never forward or publish it from a container, and never
  set `--remote-allow-origins=*` outside a throwaway machine.

Security facts: [`references/endpoints.md`](references/endpoints.md).
