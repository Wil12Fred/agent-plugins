---
name: meta-pixel-events
description: >
  Use when installing, reviewing or verifying a Meta (Facebook) Pixel — which standard
  event to send and when, a Purchase reported at the wrong value or before payment, page
  views missing in a single-page app, an ID field that accepts anything, consent before
  init, pixel and Conversions API counted twice, or proving that events fire without
  polluting a real pixel. Gives the event contract, the placement rules and a safe way
  to verify. Do not use for other analytics tools, for ad campaign strategy, or for where
  one project stores its pixel ID.
---

# Meta Pixel events

A pixel that loads is not a pixel that reports. `fbq('init', …)` with a bad ID does not
break the page, so nothing on it tells you the events are lost.

## The contract

- **`Purchase` requires `value` and `currency`.** A number and an ISO code — never a
  formatted label, never a hard-coded currency. **No valid payload means no event:** a
  conversion at zero cannot be told apart from a real one later.
- Fire it on **confirmed payment**, once: on the gateway's success return or a server
  confirmation. Not on submit, and not when the request resolves, since a declined payment
  resolves too. If the order id is at hand, use it as the event id.
- Read the payload at the moment of firing from loaded data. A callback that captured a
  placeholder sends the placeholder.
- `InitiateCheckout` when payment starts; `AddToCart` on a user's action, not on page load;
  `ViewContent` says only that a page was visited.
- A custom event (`trackCustom`) is not a standard one. Use the standard name where one exists.

## Installing

- Base code inside `<head>` on every page; its `init` and `noscript` carry the same ID.
- The base code sends one `PageView` per **load**. In a single-page app, check what route changes
  send before adding your own call, and unregister the listener. Two handlers mean double
  page views.
- `init` once per pixel. With several pixels on a page `track` fires on all; use `trackSingle`
  with the ID to address one.
- Validate the ID where it is typed and again where it is used: digits only, refusing a URL or a
  pasted `<script>`. People paste what the vendor's screen hands them, so extract the ID from a
  snippet instead of storing it.
- CSP: allow scripts from `https://connect.facebook.net`.
- By default the pixel also collects clicks and page metadata; `fbq('set','autoConfig','false',ID)`
  before `init` turns that off.

## Consent

Call `fbq('consent','revoke')` **before** `init`, on every page, and `grant` only after an
explicit yes. Whether consent is required is the site owner's decision; ask it rather than assume.

## Browser and server together

Give both the same event name and the same unique id (`eventID` as the fourth argument of
`track`, `event_id` on the server). Matching events are merged within 48 hours. Two
browser events, or two server events, are never merged: deduplication will not save a double
fire.

## Verifying without harm

1. Use a test pixel or a test site. **A probe on a live page posts real conversions** to the owner.
2. The evidence is the request to `facebook.com/tr` with `ev=<name>`, not the script tag. Block it in
   the browser while recording it, and fail the test if any was delivered.
3. Assert count **and** payload: one `Purchase`, numeric value, right currency.
4. Negative cases: no ID means no request to `connect.facebook.net`; a garbage ID is refused and
   the page still works; a declined payment sends no `Purchase`.

Parameters per event and sources: [`references/events.md`](references/events.md).
