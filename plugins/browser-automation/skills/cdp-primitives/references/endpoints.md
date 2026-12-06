# DevTools Protocol endpoints, launch and security: facts

## What CDP is, and its support status

- A JSON protocol between a debug or automation target (a browsing context, a worker) and a
  client. Instrumentation is split into domains; each has commands and events.
- Clients are assumed **trusted**, because CDP exposes high-privilege capabilities.
- It is **not a public or supported API** for Chrome and does not guarantee backwards
  compatibility. Chrome supports only its own products built on it (DevTools, Lighthouse,
  Puppeteer, ChromeDriver, its agent tooling) and recommends those for third-party
  automation.
- Three published views: tip-of-tree (everything, changes often), a stable snapshot tagged at
  Chrome 64 (a smaller subset), and the V8 inspector protocol for Node.js.
- A running browser serves the schema of its own build at `/json/protocol`.

## Launching with a debugging port (Chrome 136 and later)

- `--remote-debugging-port` and `--remote-debugging-pipe` are **ignored** when pointed at the
  default Chrome data directory. They must come with `--user-data-dir` naming a non-standard
  directory.
- Reason given: since App-Bound Encryption, attackers increasingly used remote debugging to
  extract cookies. A non-standard directory uses a different encryption key, so the real
  profile's data stays protected.
- Debugging from an editor: use a custom user data directory (already the documented setup).
- Automation: Chrome for Testing keeps the previous behaviour and is recommended.
- `--remote-debugging-port=0` lets Chrome choose the port; it writes the port and browser
  target path to stderr and to the `DevToolsActivePort` file in the profile directory.
- Headless: `--headless`. Since Chrome 132.0.6793.0 the old headless mode ships only as the
  separate `chrome-headless-shell` binary.

## HTTP endpoints

| Endpoint | Method | Returns or does |
|---|---|---|
| `/json/version` | GET | `Browser`, `Protocol-Version`, `User-Agent`, `V8-Version`, `WebKit-Version`, browser-level `webSocketDebuggerUrl` |
| `/json` or `/json/list` | GET | inspectable targets, most recently active first; `?for_tab` also lists `tab` targets |
| `/json/new?{url}` | **PUT only** | opens a page (default `about:blank`); any other verb gets 405 |
| `/json/activate/{targetId}` | GET | brings the target to the front; 404 for an unknown id |
| `/json/close/{targetId}` | GET | closes the target; 404 for an unknown id |
| `/json/protocol` | GET | full protocol schema |
| `/devtools/browser/{guid}` | WS | browser session: discovery, `Target.attachToTarget`, browser-wide control |
| `/devtools/page/{targetId}` | WS | one target's session |

- On desktop the browser socket path holds an unguessable UUID, also written to
  `DevToolsActivePort`.
- A target descriptor has `id`, `type`, `title`, `description`, `url`,
  `webSocketDebuggerUrl`, `devtoolsFrontendUrl`, and optionally `parentId` and `faviconUrl`.
  Types include `page`, `tab`, `iframe`, `worker`, `shared_worker`, `service_worker`,
  `browser`, `background_page` and `other`.
- Several clients may connect at once (since Chrome 63). When a session ends, the client gets
  `Inspector.detached` with a reason such as `target_closed`.

## Attaching from the browser session

- `Target.getTargets` lists targets; `Target.createTarget` opens one and returns its
  `targetId`.
- `Target.attachToTarget` with `flatten: true` returns a `sessionId`; commands for that
  target then carry the `sessionId`. Flat mode is planned to become the default.
- `Target.setAutoAttach` attaches to related targets (iframes, workers);
  `waitForDebuggerOnStart` pauses them until `Runtime.runIfWaitingForDebugger`.

## Security restrictions on the debugging server

- **Host header**: must be an IP address or `localhost`, otherwise 500. This is a defence
  against DNS rebinding.
- **WebSocket Origin**: a handshake carrying an `Origin` header must match
  `--remote-allow-origins` (or `*`), otherwise 403. Clients that send no `Origin` (command
  line tools, Puppeteer, Node.js) are allowed.
- **No CORS headers**, so a web page cannot read the target list with `fetch()`.
- `/json/*` responses forbid framing (`frame-ancestors 'none'`); the discovery page sends
  `X-Frame-Options: DENY`.
- [ours] These stop a web page, not a local process or anything that can reach the port over
  the network: whoever connects controls the browser and its profile. Keep the port on
  loopback and the profile disposable.

## Sources (read on 2026-12-06)

- <https://chromedevtools.github.io/devtools-protocol/>
- <https://chromedevtools.github.io/devtools-protocol/tot/Target/>
- <https://developer.chrome.com/blog/remote-debugging-port>
- <https://developer.chrome.com/docs/chromium/headless>
