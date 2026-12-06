---
name: captcha-and-bot-checks-in-tests
description: >
  Use when an automated browser check meets a CAPTCHA, a reCAPTCHA score, an "unusual
  traffic" page or any other bot refusal, and you must decide what the run reports and what
  to ask for — test keys for reCAPTCHA v2, a separate key for a v3 testing environment, or an
  allowlisted environment. Do not use for getting past, solving or evading a CAPTCHA or bot
  detection (this skill refuses that), for integrating reCAPTCHA into a site's own code
  beyond what a test needs, or for the browser protocol itself (see cdp-primitives).
---

# CAPTCHA and bot checks in automated tests

Lines marked **[ours]** are engineering advice, not the vendor's statement.

## The rule

[ours] A CAPTCHA or bot refusal is a **result to report, not an obstacle to remove.**

- Report the check as **BLOCKED**: never PASS, never FAIL. The thing under test never ran,
  so the run says nothing about it either way. A PASS hides that nothing was tested; a FAIL
  sends someone to debug code that was never reached.
- Record the evidence: the step, the URL, the status, a screenshot, and the text or element
  that showed the refusal.
- **Never try to bypass it**: no solving services, no fingerprint or user-agent tricks, no
  replayed tokens, no retry loops until it lets you through. The protection is doing its job;
  defeating it is not a test of the site and may break its terms.
- The fix comes from the **owner of the site**: a test key, a separate key for the testing
  environment, or an environment where the automation is allowlisted. Ask for it, and say in
  the report that the check stays BLOCKED until then.

## What reCAPTCHA returns, so you can recognise it

- **v3** returns a **score per request**, 0.0 (very likely a bot) to 1.0 (very likely good),
  with no user interaction. **The site decides** what to do with it; Google suggests 0.5 as a
  starting threshold and acting behind the scenes rather than blocking. [ours] So a v3 refusal
  can look like anything the site chose: an error page, a silent no-op, an extra
  verification step. Ask which.
- Tokens **expire after two minutes** and can be verified **once**; a reused or late token
  verifies as `timeout-or-duplicate`. [ours] A test that caches a token fails on this, and
  that failure is the test's, not the site's.
- Scores in staging, or soon after a site starts using v3, may differ from production because
  v3 learns from real traffic.

## What Google publishes for testing

- **v2**: dedicated **test keys** that always pass verification and show no challenge; the
  widget shows a warning so they are not used in production. The values are on the FAQ page;
  [ours] read them there, they belong in the test environment's configuration, never in
  production.
- **v3**: create a **separate key for testing environments**. Scores may still be inaccurate
  there, for the reason above.
- [ours] Neither makes a production site testable by automation. The site under test must be
  configured with the test key; you cannot supply it from the browser.

Facts and fields: [`references/recaptcha.md`](references/recaptcha.md).
