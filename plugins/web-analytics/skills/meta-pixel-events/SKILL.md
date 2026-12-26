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

Lines marked **[ours]** are engineering advice, not Meta's statement.

[ours] A pixel that loads is not a pixel that reports: prove the events, not the script tag.


## The contract

- **`Purchase` requires `value` and `currency`.** `value` is a number.
  [ours] Send `currency` as a three-letter code (Meta's examples use `USD`), never a formatted
  label or a hard-coded one, and **no valid payload means no event.**
- Meta: when a purchase is made or checkout completed, as on reaching a confirmation page.
  [ours] Fire it on **confirmed payment**, once, not on submit or when the request resolves; use
  the order id as the event id.
- [ours] Read the payload at the moment of firing from loaded data. A callback that captured a
  placeholder sends the placeholder.
- `InitiateCheckout` on entering checkout; `AddToCart` when a product is added (Meta allows a
  click or a new page's load; [ours] prefer the action); `ViewContent` says only that a page was
  visited.
- [ours] Use the standard name where one exists.

## Installing

- Base code inside `<head>` on every page; its `init` and `noscript` carry the same ID.
- The base code sends a `PageView` per **load**. In a single-page app Meta's page implies `PageView` also goes out when
  history state changes; `disablePushState` stops it, which Meta does not recommend. [ours] See
  what route changes already send before adding a call.
- [ours] `init` once per pixel. With several pixels on a page `track` fires on all; use `trackSingle`
  with the ID to address one.
- [ours] Validate the ID where it is typed and again where it is used: digits only, refusing a URL or a
  pasted `<script>`. People paste what the vendor's screen hands them, so extract the ID from a
  snippet instead of storing it.
- CSP: allow scripts from `https://connect.facebook.net`.
- By default the pixel also collects clicks and page metadata; `fbq('set','autoConfig',false,ID)`
  before `init` turns that off (the page's prose quotes `'false'`, its sample uses the boolean).

## Consent

Call `fbq('consent','revoke')` **before** `init`, on every page, and `grant` only after an
explicit yes. [ours] Ask the site owner whether consent is required.

## Browser and server together

Give both the same event name and the same unique id (`eventID` as the fourth argument of
`track`, `event_id` on the server). Later events with the same pair on the same pixel are
discarded within 48 hours. For its *other* method (`fbp` / `external_id`) Meta says it generally needs
the browser event first and discards nothing from a single source; it says neither about event
ids. [ours] Do not count on deduplication to save a double fire.

## Verifying without harm [ours]

1. Use a test pixel or a test site. **A probe on a live page posts real conversions** to the owner.
2. The evidence is the request to `facebook.com/tr` with `ev=<name>`, not the script tag. Block it in
   the browser while recording it, and fail the test if any was delivered.
3. Assert count **and** payload: one `Purchase`, numeric value, right currency.
4. Negative cases: no ID means no request to `connect.facebook.net`; a garbage ID is refused and
   the page still works; a declined payment sends no `Purchase`.

Parameters per event and sources: [`references/events.md`](references/events.md).

## Further reading

Book `digital-marketing`, sections `13.2.2` (events, pixels and server-side tracking) and
`18.1.2` (cookies, consent banners and measurement), through any `books` server. Not needed to
follow this skill.
