# When a page counts as ready: facts

## Playwright

- `page.goto(url, { waitUntil })`, default `load`:
  - `commit`: the response is received and the document has started loading;
  - `domcontentloaded`: the `DOMContentLoaded` event fired;
  - `load`: the `load` event fired;
  - `networkidle`: **discouraged**; no network connections for at least 500 ms. The docs say
    not to use it for testing and to rely on web assertions for readiness.
- `page.waitForLoadState(state?)`, default `load`: the navigation must already be committed;
  resolves at once if the document is already in that state. The docs note it is usually
  unnecessary because actions auto-wait.
- `page.waitForTimeout(ms)`: **discouraged**. "Never wait for timeout in production"; tests
  that wait for time are inherently flaky; meant for debugging only; use network events,
  visible selectors and the like.
- `page.waitForNavigation` is deprecated as inherently racy; `page.waitForURL` replaces it.

## Selenium

- `pageLoadStrategy` decides when navigation returns, by `document.readyState`:
  - `normal` (default): `complete`, all resources downloaded;
  - `eager`: `interactive`, DOM ready while images may still load;
  - `none`: does not block.
- Implicit wait: a session-wide setting for every element lookup; default 0, which errors at
  once when the element is missing.
- Explicit wait: a loop polling the application until a condition holds.
- Sleep "can fail when it doesn't sleep long enough"; the two wait mechanisms are better.
- Do not mix implicit and explicit waits: wait times become unpredictable.

## Raw CDP

- `Page.loadEventFired` and `Page.domContentEventFired` carry a monotonic `timestamp`.
- `Page.setLifecycleEventsEnabled(true)` makes the page emit `Page.lifecycleEvent` with
  `frameId`, `loaderId`, `name` and `timestamp`; the schema does not list the possible names.
  [ours] Print the names your build emits before you depend on one.
- `Page.navigate` returns the `loaderId` of the new document (absent for same-document
  navigations) and `errorText` only on failure. [ours] Filter lifecycle events by that
  `loaderId`.

## Sources (read on 2026-12-06)

- <https://playwright.dev/docs/api/class-page>
- <https://www.selenium.dev/documentation/webdriver/drivers/options/>
- <https://www.selenium.dev/documentation/webdriver/waits/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Page/>
