---
name: zeromq-request-reply
description: >
  Use when writing or reviewing ZeroMQ (libzmq) messaging code — a REQ client that hangs
  forever or fails with EFSM, adding timeouts and retries (the Lazy Pirate pattern),
  choosing ZMQ_LINGER so close and shutdown do not hang, PUB/SUB messages that never
  arrive (no subscription, slow joiner, high-water mark), or moving to DEALER/ROUTER for
  asynchronous request-reply. Do not use for other brokers or message queues, for
  ZeroMQ security (CURVE) or transport tuning, or for one project's endpoints and
  message formats — that is the project's own documentation.
---

# ZeroMQ request-reply and its failure modes

Lines marked **[ours]** are engineering advice, not the ZeroMQ guide's or reference's
statement.

## REQ/REP is a lockstep

A REQ socket must alternate `send`, `recv`, `send`, `recv`; REP the reverse. Any other
order fails (`-1`, `EFSM`). So **one lost request or reply wedges the REQ socket**: a
blocking `recv` waits forever, and you cannot resend on it.

## Lazy Pirate: the client-side fix

1. Send, then **poll with a timeout** instead of a blocking `recv`.
2. On timeout: set `ZMQ_LINGER` to `0`, **close the REQ socket, open a new one**,
   reconnect, resend.
3. After N attempts, give up and report the server as down.
4. Put a sequence number or request id in each request and check the reply carries it.

The guide's limits: no failover to another server; recovery only if the same server comes
back. [ours] A retried request may already have been executed: the server's handler must
be idempotent or deduplicate by request id.

Alternatives in libzmq: `ZMQ_RCVTIMEO` makes `recv` return `EAGAIN` instead of blocking;
`ZMQ_REQ_RELAXED` + `ZMQ_REQ_CORRELATE` let a REQ socket send again and discard late
replies to the abandoned request. [ours] Close-and-reopen remains the portable fix.

## ZMQ_LINGER

Default `-1`: on close, pending outgoing messages are kept, and **context termination
blocks until they are delivered** — to a dead peer, forever. `0` discards them at close;
a positive value is a bound in ms. [ours] Set it on every socket you might close while
the peer is gone.

## PUB/SUB loses messages by design

- A SUB socket with **no `ZMQ_SUBSCRIBE`** receives nothing.
- **Slow joiner:** a subscriber always misses what the publisher sent before its
  connection completed; a publisher with no subscribers drops everything. Sleeping is
  "extremely fragile"; synchronize instead (the guide: subscribers report ready over
  REQ/REP, the publisher waits for the expected count).
- At the **high-water mark** (default 1000 messages, not exact) PUB **drops** for that
  subscriber; `send` never blocks. [ours] If every message matters, PUB/SUB alone is the
  wrong pattern.

## Asynchronous: DEALER and ROUTER

DEALER is an asynchronous REQ (send many without waiting), ROUTER an asynchronous REP that
prefixes each message with the peer's routing id and needs it back as the first frame to
reply. A DEALER talking to REP must add the empty delimiter frame itself. ROUTER silently
drops a message to an unknown or departed peer unless `ZMQ_ROUTER_MANDATORY` makes the
send fail with `EHOSTUNREACH`. ROUTER also drops at the high-water mark; DEALER and REQ block.

Detail: [`references/sockets-and-options.md`](references/sockets-and-options.md),
[`references/patterns.md`](references/patterns.md).

## Further reading

Book `parallel-and-distributed-computing`, section `8.4` (request-reply and the Lazy Pirate client; publish-subscribe, slow joiners and the high-water mark), through any `books` server. Not needed to follow this skill.

## References

- [`references/sockets-and-options.md`](references/sockets-and-options.md) — per-socket
  rules and mute-state action, `ZMQ_LINGER`, HWM, timeouts, REQ relaxed/correlate.
- [`references/patterns.md`](references/patterns.md) — REQ/REP lockstep, Lazy Pirate,
  PUB/SUB loss, envelopes and valid socket pairs.
