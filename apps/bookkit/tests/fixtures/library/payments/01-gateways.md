# <a id="1"></a>1 Gateways

## <a id="1.1"></a>1.1 Which gateways exist

```entity
id: gw-a
type: gateway
name: Gateway A
aliases: [GA]
text: A card gateway.
attrs: {kind: card, docs: "https://gateway-a.example/docs", launched: 2024-03-01}
source: https://gateway-a.example/docs
checked: 2026-11-30
commit: a1b2c3d
```

```entity
id: gw-b
type: gateway
name: Gateway B
attrs: {kind: wallet}
source: 02-integration.md#2.1
checked: 2025-01-15
```

```entity
id: ct-north
type: country
name: North
attrs: {code: "NO"}
source: an internal list of the countries served
checked: 2026-11-30
```

```entity
id: ct-south
type: country
name: South
attrs: {code: "SO"}
source: an internal list of the countries served
checked: 2026-11-30
```

## <a id="1.2"></a>1.2 Where each gateway works

```matrix
id: gw-countries
title: Where each gateway can be used
rows: gateway
columns: country
values: ["yes", "no", "partial"]
cells:
  gw-a: {ct-north: "yes", ct-south: "partial"}
  gw-b: {ct-north: {value: "no", source: "a test payment that was refused", checked: 2025-02-01}}
notes:
  gw-a.ct-south: Cards issued abroad only.
source: each gateway's published coverage
checked: 2026-11-30
```
