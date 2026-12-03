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
the live page for any field you are about to send.** Lines marked **[ours]** are engineering advice, not
TotalPass's statement. This skill is the model and the
rules that change a design.

## Objects

- **Event** — a class, possibly recurring. **Occurrence** — one day of it, with its own
  `occurrenceUuid`. **Slot** — one person's reservation in an occurrence.
- **Place** — the gym. A partner key identifies the integrator, a place key the gym.
- Two API families, each with its own host, auth page and webhooks: **booking** and **check-in**.

`externalReference` is documented as a non-unique, loose identifier. [ours] Join on
`occurrenceUuid` and the slot id.

## Rules that decide the design

1. **A token lasts 24 hours** and is obtained with a partner key and a place key. [ours] Cache it
   per pair of keys and per API family; the docs do not say one serves both.
2. **Cancelling a class: choose the status.** `HIDDEN` stops new bookings and keeps existing ones.
   `INACTIVE` stops new bookings and **deletes existing ones**. [ours] Treat that as
   irreversible. Batches are limited to 20 occurrences and every
   field is mandatory.
3. **Slot confirmation is opt-in per place and off by default.** When on, confirm or deny within
   **5 minutes** through the `confirmation_url` in the webhook. Denying shows the booking as
   cancelled to the user. No answer in time: effect not stated. `reason` is optional; [ours] send one.
4. **Capacity cannot be reduced freely.** Updating a whole event never reduces slots; an occurrence
   cannot go below its active reservations. [ours] Model "remove capacity" as a request that may be refused.
5. **`maxTimeToCancel` marks what counts as late**, documented as
   `YYYY-MM-DD 00:00 AM/PM` (the booking-window fields say `hh:mm`); `timezone` is a separate field. `bookingWindow`, if sent, needs both limits in order, the
   later at least a minute before the class. These, with `externalReference`, are called
   the only optional fields on creation, but the schema on the same page requires fewer. [ours]
   Send them all.
6. **The documented request formats carry no offset.** [ours] Build and compare them with the occurrence's
   own `timezone`, and test what a read returns before parsing a trailing `Z` as UTC.
7. **Listing slots defaults to a week from today**; a range needs both ends and is at most 30
   days. [ours] An empty default list says nothing about older dates.
8. **Check-in is a separate webhook** (`CHECK_IN_CREATED`) with its own confirmation endpoint.
   [ours] A booking is not attendance.

## Before going live [ours]

- Use the staging booking host listed in the spec, not a production place.
- Reconcile on a schedule: list occurrences and slots and compare with your own, because the pages
  read do not describe webhook retries or signatures. Make every handler idempotent by slot id.
- Test the documented effects in staging before relying on them.
- The documented example payloads carry personal data (name, email, phone, document number). Log
  ids, not payloads.

Facts per endpoint and sources: [`references/booking-api.md`](references/booking-api.md).
