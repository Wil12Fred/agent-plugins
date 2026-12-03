---
name: totalpass-partner-api
description: >
  Use when connecting a gym or class-booking system to TotalPass — authenticating a
  place, publishing events and occurrences, hiding or cancelling a class without losing
  reservations, confirming or denying a booking in time, cancellation deadlines, seat
  maps, or check-in webhooks. Gives the object model, the publicly documented rules and
  the checks to make before trusting them. Do not use for other fitness aggregators, for
  the corporate benefits and eligibility APIs, or for one project's incidents and
  mappings.
---

# TotalPass partner API

The documentation is public at <https://dev.totalpass.com> (index: `/llms.txt`). **Read
the live page for any field you are about to send.** This skill is the model and the
rules that change a design.

## Objects

- **Event** — a class, possibly recurring. **Occurrence** — one day of it, with its own
  `occurrenceUuid`. **Slot** — one person's reservation in an occurrence.
- **Place** — the gym. A partner key identifies the integrator, a place key the gym.
- Two API families with separate hosts and webhooks: **booking** and **check-in**.

Join on `occurrenceUuid` and the slot id. `externalReference` is documented as non-unique and
informational, so it must not be a key.

## Rules that decide the design

1. **A token lasts 24 hours and is per place.** Cache it per pair of keys, renew before expiry, and
   never mix two places' tokens.
2. **Cancelling a class: choose the status.** `HIDDEN` stops new bookings and keeps existing ones.
   `INACTIVE` stops new bookings and **deletes existing ones**. Using the wrong one is
   irreversible for the customer. Batches are limited to 20 occurrences and every
   field is mandatory.
3. **Slot confirmation is opt-in per place and off by default.** When on, confirm or deny within
   **5 minutes** through the `confirmation_url` in the webhook. Denying shows the booking as
   cancelled to the user. Send one of the enumerated reasons.
4. **Capacity cannot be reduced freely.** Updating a whole event never reduces slots; an occurrence
   cannot go below its active reservations. Model "remove capacity" as a request that may be refused.
5. **`maxTimeToCancel` marks what counts as late**, in the local `YYYY-MM-DD hh:mm AM/PM`
   format with a separate `timezone`. `bookingWindow`, if sent, needs both limits in order, the
   later at least a minute before the class. These, with `externalReference`, are the
   only optional fields on creation.
6. **The documented request formats carry no offset.** Build and compare them with the occurrence's
   own `timezone`, and test what a read returns before parsing a trailing `Z` as UTC.
7. **Listing slots defaults to a week from today**; a range needs both ends and is at most 30
   days. An empty list for an older date is not evidence that nothing existed.
8. **Check-in is a separate webhook** (`CHECK_IN_CREATED`) with its own confirmation endpoint.
   A booking is not attendance.

## Before going live

- Use the staging booking host listed in the spec, not a production place.
- Reconcile on a schedule: list occurrences and slots and compare with your own, because the pages
  read do not describe webhook retries or signatures. Make every handler idempotent by slot id.
- **Verify that the other side honours what you sent** — a denied slot disappears, a late
  cancellation is marked. Record your own evidence; do not assume the sentence in the docs.
- Personal data (name, email, phone, document number) arrives in every booking webhook. Log ids,
  not payloads.

Facts per endpoint and sources: [`references/booking-api.md`](references/booking-api.md).
