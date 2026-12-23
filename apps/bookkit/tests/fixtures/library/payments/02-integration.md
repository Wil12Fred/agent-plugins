# <a id="2"></a>2 Integration

How a gateway is put to work, and where its payments are recorded afterwards. A client never
integrates a gateway: the studio's staff does it once, and every payment after that goes through
the gateway the studio chose, in the countries where that gateway works.

## <a id="2.1"></a>2.1 Integrating Gateway A
<!-- audience: staff -->

```procedure
id: integrate-a
title: Integrate Gateway A
applies_to: [gw-a]
preconditions:
  - {id: p-account, text: "A merchant account with the gateway."}
steps:
  - {id: s-keys, text: "Copy the keys from the gateway's dashboard.", check: "The test payment is accepted."}
  - {id: s-enable, text: "Turn the gateway on in the admin's payment settings."}
result: Payments go through Gateway A.
source: https://gateway-a.example/docs
checked: 2026-11-30
```

## <a id="2.2"></a>2.2 Where a payment is recorded
<!-- audience: staff -->

```pointer
id: where-payment
question: Where is a payment made with Gateway A recorded?
look: {kind: table, name: payments}
how: Filter by the gateway and the date of the payment.
resolver: payments-by-gateway
applies_to: [gw-a]
source: the admin's payment screen
checked: 2026-11-30
```
