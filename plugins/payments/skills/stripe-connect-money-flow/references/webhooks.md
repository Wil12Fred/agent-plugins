# Stripe webhooks

Further reading (not a step), through any `books` server: book `web-back-end`, section `17.2.3` (receiving webhooks: signatures, replay, idempotency, retries).

- **Signature.** The header carries `t` and one or more `v1` (several while a secret is
  being rolled, up to 7 days). Sign `t + "." + raw body` with HMAC-SHA256 and the
  endpoint's secret; compare in constant time with **every** `v1`; then check the age.
  Library default tolerance is 5 minutes, and `0` disables the check. Ignore other
  schemes, unknown entries and the unsigned debugging entries (`secret`, `destination`,
  `payload`).
- **Raw body.** A framework that parses and re-serialises breaks verification.
- **Secret per endpoint and per mode.** Test and live differ even at the same URL.
- **Retries.** Live: up to three days with exponential back-off. Sandbox: three attempts
  over a few hours. Each retry has a new timestamp and signature. A redirect counts as a
  failure. A manual resend that succeeds does not cancel the automatic ones.
- **Manual resend.** 15 days from the Dashboard, 30 from the CLI.
- **Duplicates.** Same event twice: compare event id. Two events for one fact: compare
  `data.object` id and `type`.
- **Order.** Not guaranteed. Fetch what is missing instead of waiting.
- **API version.** Fixed when the event occurs, not when it is read. The same section names both
  the account's version and the destination's specified version: check which your destination has.
- **Connect.** Choose the scope on the destination: own account, or connected accounts.
  [ours] A platform with both direct and destination charges should expect to need both.

## Sources (read on 2026-12-03)

- <https://docs.stripe.com/webhooks>
