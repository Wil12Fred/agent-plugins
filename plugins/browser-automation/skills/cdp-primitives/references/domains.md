# Page, Runtime, Network and Emulation: facts

From the tip-of-tree protocol schema. Fields marked experimental there are marked *(exp)*
here; they may change or vanish between builds.

## Message shape

- Commands and events are JSON objects of a fixed structure, sent over the target's WebSocket.
- [ours] In practice a command is `{"id", "method": "Domain.command", "params"}`, its reply
  echoes the `id` with `result` or `error`, and an event has `method` and `params` and no
  `id`; on a flat browser session both also carry `sessionId`. Match replies by `id`.

## Page

- `Page.enable`: start Page notifications.
- `Page.navigate(url, referrer?, transitionType?, frameId?)` returns `frameId`, `loaderId`
  (absent for a same-document navigation) and `errorText`, which is present **only** when the
  navigation failed.
- `Page.setLifecycleEventsEnabled(enabled)`, then `Page.lifecycleEvent` with `frameId`,
  `loaderId`, `name`, `timestamp`. The schema does not enumerate the names.
- `Page.loadEventFired` and `Page.domContentEventFired` carry a `timestamp`.
- `Page.captureScreenshot(format?, quality?, clip?, captureBeyondViewport? (exp),
  fromSurface? (exp))` returns `data`, base64. Format defaults to png; quality applies to jpeg
  only; `clip` is a `Viewport` (`x`, `y`, `width`, `height`, `scale`) in device-independent
  pixels.

## Runtime

- `Runtime.evaluate(expression, ...)` evaluates on the page's global object unless
  `contextId` names another context. Useful options: `returnByValue` (JSON value instead of a
  remote object), `awaitPromise` (wait for a returned promise), `userGesture`, `timeout`
  (exp).
- Returns `result` (a `RemoteObject`) and, when the expression threw, `exceptionDetails`.

## Network

- `Network.enable(maxPostDataSize?, maxTotalBufferSize? (exp), maxResourceBufferSize? (exp))`
  starts network events. The buffer sizes bound how many bytes of payload the session keeps.
- `Network.requestWillBeSent`: `requestId`, `loaderId`, `documentURL`, `request`,
  `timestamp`, `wallTime`, `initiator`, `type?`, `frameId?`, and `redirectResponse` when the
  request is the continuation of a redirect.
- `Network.responseReceived`: `requestId`, `loaderId`, `timestamp`, `type`, `response`. The
  `Response` holds `url`, `status`, `statusText`, `headers`, `mimeType`, `remoteIPAddress?`,
  `protocol?`, `fromDiskCache?`, `fromServiceWorker?`, `fromPrefetchCache?`,
  `encodedDataLength` and `timing?`.
- `Network.dataReceived`: `dataLength` and `encodedDataLength` (smaller when compressed).
- `Network.loadingFinished`: `requestId`, `timestamp`, `encodedDataLength` (total bytes
  received).
- `Network.loadingFailed`: `requestId`, `timestamp`, `type`, `errorText`, `canceled?`,
  `blockedReason?`, `corsErrorStatus?`.
- `Network.getResponseBody(requestId)` returns `body` and `base64Encoded`.
- `RequestId`: unique per network request; it does **not** identify the individual HTTP
  requests within one network request (a redirect chain).
- `timestamp` is `MonotonicTime` (seconds from an arbitrary point); `wallTime` is seconds
  since the Unix epoch. [ours] Subtract timestamps for durations; use `wallTime` only to
  print a clock time.
- `Network.setCacheDisabled(cacheDisabled)` bypasses the cache for each request.

## Emulation

- `Emulation.setDeviceMetricsOverride(width, height, deviceScaleFactor, mobile, ...)`
  overrides `window.screen` size, `innerWidth`/`innerHeight` and the device-width media
  queries. `0` disables a value; `mobile` also turns on viewport meta handling, overlay
  scrollbars and text autosizing. `Emulation.clearDeviceMetricsOverride` undoes it.
- `Emulation.setUserAgentOverride(userAgent, acceptLanguage?, platform?, userAgentMetadata?)`.
  Client Hint headers are sent only when `userAgentMetadata` is set.

## Sources (read on 2026-12-06)

- <https://chromedevtools.github.io/devtools-protocol/tot/Page/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Runtime/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Network/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Emulation/>
- <https://chromedevtools.github.io/devtools-protocol/>
