# reCAPTCHA behaviour relevant to automated tests: facts

## v3: a score, and the site decides

- v3 returns a score for each request without interrupting the user.
- Range 0.0 to 1.0: 1.0 is very likely a good interaction, 0.0 very likely a bot.
- The site chooses the action for a score. Google suggests a 0.5 threshold to start, and
  recommends acting behind the scenes (for example, asking for a second factor on a
  low-scoring login) rather than blocking traffic.
- Actions name the places reCAPTCHA runs; the verifying side should check that the returned
  action is the expected one. Names are alphanumeric, slashes and underscores, not
  user-specific.
- Call `execute` when the user takes the protected action, not on page load, because tokens
  expire after two minutes.
- Scores in staging, or shortly after deployment, may differ from production, because v3
  learns from real traffic. Google suggests running it first without taking action, then
  setting thresholds from the site's own traffic.

## Verifying a token (server side)

- `POST https://www.google.com/recaptcha/api/siteverify` with `secret`, `response` (the
  token) and optionally `remoteip`.
- Response: `success`, `challenge_ts`, `hostname` (or `apk_package_name` on Android),
  optional `error-codes`; for v3 also `score` and `action`.
- Error codes: `missing-input-secret`, `invalid-input-secret`, `missing-input-response`,
  `invalid-input-response`, `bad-request`, `timeout-or-duplicate` (too old, or already used).
- A token is valid for two minutes and can be verified only once.

## Testing

- **v2**: Google publishes a test site key and secret key (on the FAQ page). With them the
  widget never shows a challenge and every verification passes; it displays a warning so they
  are not used for production traffic.
- **v3**: create a separate key for testing environments. Scores there may be inaccurate,
  since v3 relies on seeing real traffic.

## When a user is refused

- The widget can show "your computer or network may be sending automated queries". Causes
  listed include a shared network with abusive traffic, a suspicious address from the
  provider, or a site under heavy attack.
- [ours] An automated test runner on shared cloud addresses fits that description. Report the
  run as BLOCKED and ask the site owner for a test key or an allowlisted environment.

## Sources (read on 2026-12-06)

- <https://developers.google.com/recaptcha/docs/v3>
- <https://developers.google.com/recaptcha/docs/verify>
- <https://developers.google.com/recaptcha/docs/faq>
