# libzmq sockets and options

## Socket types

| Type | Rule | At high-water mark ("mute") |
|---|---|---|
| `REQ` | strict send, then receive; reply matched to the last request; messages never discarded | blocks |
| `REP` | strict receive, then send; reply goes to the sender of the last request, discarded silently if it is gone | — |
| `DEALER` | round-robin send, fair-queued receive; no alternation | blocks (also with no peers when `ZMQ_IMMEDIATE` is set) |
| `ROUTER` | prepends the peer's routing id on receive; uses the first frame to choose the peer on send; unknown peer: dropped silently, or `EHOSTUNREACH` with `ZMQ_ROUTER_MANDATORY=1` | drops |
| `PUB` | fans out to subscribers; `zmq_send` never blocks; no receive | drops for that subscriber |
| `SUB` | receive only; starts with no subscription (`ZMQ_SUBSCRIBE`); no send | — |

## Options

- `ZMQ_LINGER` (default `-1`, infinite): `-1` keeps pending messages after close and
  context termination blocks until they are sent; `0` discards them immediately at
  `zmq_close()`/`zmq_disconnect()`; a positive value is an upper bound in milliseconds.
- `ZMQ_SNDHWM` / `ZMQ_RCVHWM` (default `1000` messages; `0` = no limit): reaching it puts
  the socket in an exceptional state where, by type, it blocks or drops. Not exact: the
  real send limit may be up to 90% lower.
- `ZMQ_RCVTIMEO` / `ZMQ_SNDTIMEO` (default `-1`, block forever): `0` returns at once with
  `EAGAIN`; a positive value waits that many milliseconds, then `EAGAIN`.
- `ZMQ_REQ_RELAXED` (default `0`): when `1`, a REQ socket may send again before a reply;
  earlier replies may be discarded and the new request goes to the next peer. The reference
  recommends `ZMQ_REQ_CORRELATE` with it, or a late reply to an aborted request can be
  reported as the reply to the new one.
- `ZMQ_REQ_CORRELATE` (default `0`): when `1`, REQ prefixes each request with a request-id
  frame and drops replies that do not carry it.

## Sources (read on 2026-12-06)

- <https://libzmq.readthedocs.io/en/latest/zmq_socket.html> (reached from <https://api.zeromq.org/master:zmq-socket>)
- <https://libzmq.readthedocs.io/en/latest/zmq_setsockopt.html> (reached from <https://api.zeromq.org/master:zmq-setsockopt>)
