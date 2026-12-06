# ZeroMQ patterns: request-reply, Lazy Pirate, PUB/SUB

## REQ/REP lockstep

- The REQ-REP pair is in lockstep: the client sends then receives; the service receives
  then sends. Any other sequence, e.g. two sends in a row, returns `-1` from the call.
- Used other than strictly, a REQ socket returns the error `EFSM`. If the server crashes
  or a message is lost, the basic client hangs forever.

## Lazy Pirate (client-side reliability)

- Poll the REQ socket with a timeout and receive only when a reply has arrived.
- If no reply within the timeout, resend; after several failures, abandon.
- A REQ socket cannot resend, so close it and open a new one after an error — the guide's
  "brute force" solution. Its examples set linger to `0` before closing so the close does
  not wait on the stale message.
- The example client numbers requests and checks replies come back in order.
- The guide prefers this over switching to DEALER, which would mean re-implementing REQ's
  envelope and could deliver unexpected replies.
- Pros: simple; works with unchanged clients and servers; ZeroMQ retries the reconnection.
  Con: no failover to a backup server.

## PUB/SUB

- A subscriber must set a subscription with `ZMQ_SUBSCRIBE` or it receives nothing;
  several subscriptions combine (any match delivers).
- One-way: sending on SUB is an error; PUB must not receive.
- **Slow joiner:** the subscriber always misses the first messages the publisher sends,
  because connecting takes time while the publisher is already sending.
- A publisher with no subscribers drops every message.
- Sleeping before publishing is called extremely fragile. To synchronize, the guide's
  example has each subscriber subscribe, then signal readiness over REQ/REP; the
  publisher, told how many to expect, waits for all before publishing.
- Slow subscribers over TCP make messages queue at the publisher; the high-water mark
  protects against that.
- Bind the PUB, connect the SUB, unless the network forbids it.

## Envelopes and socket pairs

- REQ adds an empty delimiter frame before the body; REP strips and keeps the envelope to
  route the reply.
- DEALER is like an asynchronous REQ and does not add the delimiter; ROUTER is an
  asynchronous REP that adds an identity frame.
- Valid pairs: REQ–REP, DEALER–REP, REQ–ROUTER, DEALER–ROUTER, DEALER–DEALER,
  ROUTER–ROUTER. Invalid: REQ–REQ, REQ–DEALER, REP–REP, REP–ROUTER.

## Sources (read on 2026-12-06)

- <https://zguide.zeromq.org/docs/chapter1/>
- <https://zguide.zeromq.org/docs/chapter2/>
- <https://zguide.zeromq.org/docs/chapter3/>
- <https://zguide.zeromq.org/docs/chapter4/>
