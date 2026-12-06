# browser-automation

3 skills about driving and measuring a Chromium browser, written from public documentation
only. Each `SKILL.md` holds the decisions and traps; `references/` holds the facts, every page
ending in its sources and the day they were read.

| Skill | Answers |
|---|---|
| `cdp-primitives` | starting Chrome with a debugging port and its own profile, `/json/version` and `/json/list`, attaching to a target, the Page, Runtime, Network and Emulation commands a script needs, pairing a request with its response, who can reach the port |
| `measuring-a-page` | waiting for a signal instead of a sleep, the network log of one action, screenshots at a fixed viewport, a trace, and when Selenium or Playwright hides what you need to measure |
| `captcha-and-bot-checks-in-tests` | what reCAPTCHA v2 and v3 return, test keys and separate testing keys, and why a CAPTCHA or bot refusal in an automated check is reported as BLOCKED |

The third skill never describes how to get past a CAPTCHA or a bot check. A refusal means the
thing under test never ran; the fix is a test key or an allowlisted environment from the owner
of the site.

`[ours]` marks engineering advice; what is not marked is the vendor's published statement.
What may be written here, and what may not: *Integrations: public behaviour only* in
[`CONTRIBUTING.md`](../../CONTRIBUTING.md). A vendor changes its pages without notice, and the
DevTools Protocol itself promises no backwards compatibility: a reference is a dated reading,
not a guarantee.

Claude Code reads `.claude-plugin/plugin.json`, Codex `.codex-plugin/plugin.json`; both point
at the same `skills/`.
