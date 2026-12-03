# transbank-sandbox

Drive Transbank's **integration** environment through its documented REST API: Oneclick Mall
(inscription, charge, status, refund) and Webpay Plus (create, commit, status, refund), with the
published test cards. It needs nothing else from this repository but `opscore`.

Written from the public documentation alone. **Run against the integration service on 2026-12-03**:
inscription (approved, rejected, cancelled), one-store charge, status, partial and final refund,
deletion, and Webpay Plus create, commit, status and refund. Observed: a partial refund leaves
`PARTIALLY_NULLIFIED`; charging a deleted inscription is HTTP 422, not code -96; `finish` after a
cancel is `-96`. A deletion that timed out (exit 8) had
happened: ask before repeating. **Not run:** a charge on two stores, USD. There is no production mode;
the production host is refused.

## Command

```bash
transbank-sandbox cards | authentication
transbank-sandbox inscription start --username U --email E --response-url URL
transbank-sandbox inscription returned 'TBK_TOKEN=...'     # what a return means
transbank-sandbox inscription finish TOKEN [--reveal]      # within 60 s of the return
transbank-sandbox inscription delete --username U
transbank-sandbox oneclick authorize ORDER --username U --detail STORE:ORDER:AMOUNT[:INSTALLMENTS]
transbank-sandbox oneclick status ORDER
transbank-sandbox oneclick refund ORDER --store S --detail-order O --amount A
transbank-sandbox webpay create ORDER --amount A --session S --return-url URL
transbank-sandbox webpay commit|status TOKEN
transbank-sandbox webpay refund TOKEN --amount A
transbank-sandbox config show | example
```

`--json` and `--quiet` go before the subcommand. **Every write is refused** (exit 5) without
`--confirm-prod-write`; `--dry-run` prints the exact request and sends nothing.

- `approved` needs `response_code` 0 **and** status `AUTHORIZED`, for every detail. HTTP 200
  alone proves nothing. A refund's `refunded` needs `REVERSED`, or `NULLIFIED` with code 0.
- Amounts are exact decimals: whole pesos, `--currency USD` for two decimals.
- Only a status query is repeated. A charge that gets no answer exits 8: ask `status` first.
- `tbk_user` is hidden unless `--reveal`, and read from configuration to charge.
- `--detail` takes buy orders without a colon; the library takes every documented character.

## Library

```python
from transbank_sandbox import Client, config, operations, results

call = operations.status("order-1")  # validated, printable, not sent
results.oneclick(Client(config.load()).perform(call, "oneclick"))
```

## Configuration

Option → environment → `$XDG_CONFIG_HOME/transbank-sandbox/config.toml` (or the file in
`TRANSBANK_SANDBOX_CONFIG`) → default. Every variable is `TRANSBANK_SANDBOX_` + the key in
capitals.

| Key | Default | |
|---|---|---|
| `base_url` | the integration host | it or this machine; nothing else |
| `oneclick_code`, `webpay_code` | refused when unset | commerce codes, 12 digits |
| `api_secret` | refused when unset | secret |
| `tbk_user` | refused when unset | the inscription to charge or delete; secret |
| `timeout` | `30` | seconds per call |
| `retries` | `2` | times a status query is repeated (0 to 5) |

The integration codes and key are public and are **not** in here: copy them from
[Cómo empezar](https://www.transbankdevelopers.cl/documentacion/como_empezar#codigos-de-comercio).

## Sources (read on 2026-12-03)

- T1 hosts, cards, authentication: <https://www.transbankdevelopers.cl/documentacion/como_empezar>
- T2 Oneclick reference: <https://www.transbankdevelopers.cl/referencia/oneclick>
- T3 Oneclick guide (returns, 60 seconds): <https://www.transbankdevelopers.cl/documentacion/oneclick>
- T4 Webpay reference: <https://www.transbankdevelopers.cl/referencia/webpay>
- T5 Webpay Plus guide (`token_ws`): <https://www.transbankdevelopers.cl/documentacion/webpay-plus>

T2 types a buy order as a number and allows letters in it; it is text here. Its sample answer
to `start` names a production form; the command warns when the real one does.

## Left out

- **Typing in Transbank's form.** Its structure is not documented. Future, if ever; a person does it.
- **Deferred capture.** T2 gives the store code two different lengths and types.
- **Webpay Plus Mall** and Transacción Completa. Not needed yet.
- **The general rejection codes**: they are on another page; only Oneclick's own are explained.

## Prove it first

1. Set the codes and key from T1. `transbank-sandbox config show`: the host is integration.
2. `inscription start ... --response-url` a page of yours that shows its parameters, dry and then
   with `--confirm-prod-write`. `integration` must be true.
3. POST the form with a browser, use the approved Visa of `cards` and `authentication`. Within 60
   seconds, `inscription finish TOKEN --reveal --confirm-prod-write`: `approved` true. Keep
   `tbk_user` in the environment.
4. Start again with the rejected Mastercard: `approved` false. Again, cancelling on the form:
   compare the parameters with `inscription returned`.
5. `oneclick authorize` a small amount on one store, then `status`: both approved. Then two
   stores in one call.
6. `oneclick refund` part, then the rest: note `type` each time, and `balance` in `status`.
7. `webpay create`, pay in the browser, `commit`, `status`, `refund`.
8. `inscription delete`, then `authorize`: expect a refusal (HTTP 422 was observed).
