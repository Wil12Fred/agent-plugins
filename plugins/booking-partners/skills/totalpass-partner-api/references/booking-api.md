# Booking and check-in facts

- Authentication: `POST /partner/auth` with `partner_api_key` and `place_api_key`; the JWT must be
  renewed every 24 hours. The partner key comes from TotalPass, the place key from the gym.
  Bearer token afterwards.
- Booking hosts: `booking-api.totalpass.com` and `booking-api.staging.totalpass.com`. Check-in hosts:
  `gym-service-api.totalpass.com` and `gym-service-api.staging.totalpass.com`. Each family documents
  `/partner/auth` on its own host; whether one token serves both is not stated.
- Creating an occurrence: all fields mandatory except `bookingWindow`, `maxTimeToCancel` and
  `externalReference`, says the text; the schema's `required` list on the same page is shorter (title,
  responsible, duration, slots, timezone, planId, eventDate, startTime). [ours] Send all and verify in
  staging. `timezone` takes `pt-BR` or `es-MX`. `status` is `ACTIVE`, `INACTIVE` or
  `HIDDEN`.
- Visibility endpoint: up to 20 occurrences, all fields mandatory, default active.
- Deny reasons (optional field): `reason_not_provided`, `class_overbooked`, `api_error`, `denied_by_gym`,
  `user_not_elegible` (spelled so), `monthly_limit_exceeded`, `unavailable_spot`,
  `user_already_in_class`, `canceled_event`. State: `confirmed` or `denied`.
- Updating an event rewrites all of its occurrences; slots can only grow. Updating an occurrence's slots
  can also set `availablePositions` when it has a seat map.
- A seat map in use by an event yet to take place cannot be deleted.
- Check-in webhooks: type `CHECKIN` is the only one available. The notification carries a
  confirmation endpoint with a token, start and expiry.

## Sources (read on 2026-12-03)

- <https://dev.totalpass.com/llms.txt>
- <https://dev.totalpass.com/reference/post_partner-auth> (booking)
- <https://dev.totalpass.com/reference/post_partner-auth-1> (check-in)
- <https://dev.totalpass.com/reference/post_partner-event-occurrence-1>
- <https://dev.totalpass.com/reference/post_partner-event-occurrence-status-1>
- <https://dev.totalpass.com/reference/put_partner-slot-confirmslot-slotid-2>
- <https://dev.totalpass.com/reference/put_partner-places-update-configs-1>
- <https://dev.totalpass.com/reference/put_partner-events-eventid-1>
- <https://dev.totalpass.com/reference/put_partner-event-occurrence-occurrenceuuid-slot-1>
- <https://dev.totalpass.com/reference/get_partner-slot-2>
- <https://dev.totalpass.com/reference/post_partner-webhook-create>
- <https://dev.totalpass.com/reference/post_webhook-confirmations-token>
