# What each tool exposes for measurement: facts

## Playwright

- Request and response events: `page.on('request')`, `page.on('response')`,
  `page.on('requestfinished')`, `page.on('requestfailed')`. The request object in the event
  is read-only; changing a request goes through `page.route()` or `browserContext.route()`.
- HTTP error statuses such as 404 or 503 complete with `requestfinished`, not
  `requestfailed`; `requestfailed` is for failures such as a timeout, with
  `request.failure().errorText`.
- `page.waitForResponse(urlOrPredicate)`: create the promise before the action that triggers
  the request, then await it.
- `request.timing()`: resource timing. `startTime` is milliseconds since the Unix epoch; the
  other values are milliseconds relative to it, `-1` when not available. Most values arrive
  with the response; `responseEnd` when the request finishes.
- `page.screenshot({ animations: "disabled" })` stops CSS animations, transitions and Web
  Animations: finite ones are fast-forwarded to completion (firing `transitionend`), infinite
  ones reset to their initial state. Default is `"allow"`.
- `browserContext.newCDPSession(page)` opens a raw CDP session; CDP sessions are supported on
  Chromium-based browsers only. `session.send(method, params)` and `session.on(event)`.

## Selenium

- Chrome and Edge offer a method to send basic CDP commands; it does not cover features that
  need two-way communication.
- CDP support is temporary until WebDriver BiDi is implemented; the CDP pages are being phased
  out in favour of the BiDi pages.
- CDP is not designed for testing and has no stable API, so behaviour depends on the browser
  version; Selenium supports the three most recent Chrome versions and bindings may need code
  changes when CDP changes.
- WebDriver BiDi is the W3C bidirectional protocol: a WebSocket alongside WebDriver that
  streams browser events, for network interception, console logs and other events. Selenium
  exposes network features through a `network` namespace and aims at high-level APIs rather
  than documenting the low-level domains.

## Raw CDP: tracing and metrics

- `Tracing.start(categories?, transferMode?, traceConfig?, ...)` and `Tracing.end`. With the
  default `ReportEvents` transfer, events arrive as `Tracing.dataCollected` (experimental),
  then `Tracing.tracingComplete`; with `ReturnAsStream`, `tracingComplete` carries a stream
  handle.
- `tracingComplete.dataLossOccurred` is true when trace data is known to be lost, for example
  because the ring buffer wrapped.
- `Performance.enable` then `Performance.getMetrics` returns current run-time metrics.
- `Network.setCacheDisabled(true)` ignores the cache for each request.

## Sources (read on 2026-12-06)

- <https://playwright.dev/docs/network>
- <https://playwright.dev/docs/api/class-page>
- <https://playwright.dev/docs/api/class-request>
- <https://playwright.dev/docs/api/class-browsercontext>
- <https://playwright.dev/docs/api/class-cdpsession>
- <https://www.selenium.dev/documentation/webdriver/bidi/cdp/>
- <https://www.selenium.dev/documentation/webdriver/bidi/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Tracing/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Performance/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Network/>
