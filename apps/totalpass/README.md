# totalpass

A client for TotalPass's public partner API: log in, read and change events, occurrences,
slots, plans and webhooks, and summarise what a place publishes. It needs nothing else from
this repository but `opscore`.

Written from the public documentation alone. **It has never been run against the service**,
staging included: see *Prove it first*.

## Command

```bash
totalpass auth login | forget                 # a token is kept, never printed
totalpass events list | summarise [--file saved.json]
totalpass events create|update --file body.json
totalpass occurrences show UUID | create | update | capacity | status | delete
totalpass slots list --from 2030-01-01 --to 2030-01-07
totalpass slots cancel|confirm|deny SLOT
totalpass plans list
totalpass place slot-confirmation on|off
totalpass webhooks get | subscribe URL | delete | read --file received.json
totalpass checkin-webhooks list | create URL | update URL | delete
totalpass config show | example
```

`--json`, `--quiet` and `--confirm-production` go before the subcommand.

**Every write is refused** (exit 5) without
`--confirm-prod-write`; `--dry-run` prints the exact request and sends nothing. A
dry run needs no key and opens no connection.

- A production host must be configured **and** every call, reads included, needs
  `--confirm-production`.
- `occurrences status INACTIVE` deletes reservations already made, so it also needs
  `--accept-deleted-reservations`. `HIDDEN` keeps them.
- Slots show no `user` unless `--personal-data`. API keys that answers repeat are always hidden.
- Only a GET is repeated. A write that gets no answer exits 8: look before repeating it.
- A token is kept 24 hours minus `token_margin`, per host, partner and place. A refused one is
  forgotten; a read then logs in once more, a write does not.

## Library

```python
from totalpass import Client, operations, summarise

client = Client.load()  # production_confirmed=True for production
call = operations.cancel_slot("id")  # validated, printable, not sent
call.view()
client.perform(call)
summarise(client.perform(operations.events()))
```

`Client(settings, transport=...)` takes a `opscore.rest.Transport`, so tests need no network.

## Configuration

Option → environment → `$XDG_CONFIG_HOME/totalpass/config.toml` (or the file in
`TOTALPASS_CONFIG`) → default. Every variable is `TOTALPASS_` + the key in capitals.

| Key | Default | |
|---|---|---|
| `booking_url` | staging | booking API: staging, production or this machine |
| `checkin_url` | staging | check-in API: the same |
| `partner_api_key`, `place_api_key` | refused when unset | secrets |
| `cache_tokens` | `true` | keep tokens on disk, mode 0600 |
| `cache_dir` | `$XDG_CACHE_HOME/totalpass` | where |
| `token_margin` | `300` | seconds before 24 h at which a token is renewed |
| `timeout` | `30` | seconds per call |
| `retries` | `2` | times a read is repeated (0 to 5) |

## Sources (read on 2026-12-03)

Index <https://dev.totalpass.com/llms.txt>; <https://dev.totalpass.com/docs/authenticate>.
Below, `R` is `https://dev.totalpass.com/reference`.

| | |
|---|---|
| Auth | `R/post_partner-auth`, `R/post_partner-auth-1` |
| Events | `R/post_partner-events-1`, `R/get_partner-events-1`, `R/put_partner-events-eventid-1`, `R/delete_partner-events-id-1` |
| Occurrences | `R/post_partner-event-occurrence-1`, `R/put_partner-event-occurrence-occurrenceuuid-1`, `R/delete_partner-event-occurrence-occurrenceuuid-1`, `R/put_partner-event-occurrence-occurrenceuuid-slot-1`, `R/post_partner-event-occurrence-status-1`, `R/get_partner-events-occurrenceuuid-1` |
| Slots | `R/get_partner-slot`, `R/delete_partner-slot-slotid`, `R/put_partner-slot-confirmslot-slotid` |
| Plans, place | `R/get_partner-plans`, `R/put_partner-places-update-configs-1` |
| Webhooks | `R/post_partner-webhook-subscribe`, `R/get_partner-webhook`, `R/delete_partner-webhook`, `R/post_partner-webhook-create`, `R/put_partner-webhook-update`, `R/delete_partner-webhook-delete-type`, `R/get_partner-webhook-get`, `R/post_webhook-confirmations-token` |

Where the pages disagree with themselves:

- The prose says every field is mandatory, the schemas list fewer. The schemas are followed.
- A time is "only hh:mm AM/PM", and one example sends `15:00`. The text is followed.
- A read answers `...Z` for what a write takes as local time. Dates are passed through as text.

## Left out

- **Confirming a check-in.** The page gives one staging host, joins the path to it twice, and
  names no production host; the address arrives in the notification, unsigned.
- **Verifying a webhook.** No signature is documented. Read the slot back before acting.
- **Seat maps, the corporate, eligibility and legacy APIs.** Not needed yet.

## Prove it first

With staging keys from TotalPass, in order. Stop at the first surprise.

1. `totalpass config show`: both hosts are staging. `totalpass auth login`, twice: `cached` is
   false, then true.
2. `totalpass plans list` and `events list`: compare with the panel. Note whether `eventDate`
   is local or UTC for a class whose hour you know.
3. `occurrences create --file` a class a month away, first without and then with
   `--confirm-prod-write`. Check its hour in the app, then `occurrences show`.
4. `occurrences capacity UUID --slots 2`, book it with a test user, then `--slots 0`: expect a 422.
5. `occurrences status HIDDEN UUID`: the booking survives. `ACTIVE` again.
6. `webhooks subscribe` a URL of yours, book again, `webhooks read --file` what arrived.
7. `place slot-confirmation on`, book, `slots deny SLOT --reason class_overbooked`, and look at
   the app. Book again, `slots confirm`.
8. `slots cancel`, `occurrences delete`, `place slot-confirmation off`, `webhooks delete`.
9. After 24 hours, `events list` still works (a new login).
10. `checkin-webhooks create`, `list`, `delete`. Only the one type is documented.
