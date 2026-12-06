# Redis lists as a reliable queue

## The problem

- A queue built from a push on the producer side and `RPOP`/`BRPOP` (or `BLPOP`) on the
  consumer side is not reliable: when the pop returns, the element exists only in the
  client, and is lost if the client crashes or the network fails before processing.

## The pattern

- `LMOVE source destination LEFT|RIGHT LEFT|RIGHT` (6.2.0, O(1)) atomically pops from one
  end of `source` and pushes to one end of `destination`, returning the element; nil if
  `source` does not exist. `LMOVE ... RIGHT LEFT` equals the deprecated `RPOPLPUSH`.
- `BLMOVE ... timeout` (6.2.0) is the blocking form: timeout is a double in seconds, `0`
  blocks indefinitely, nil on timeout. Inside `MULTI`/`EXEC` or Lua it behaves exactly like
  `LMOVE`. It replaces the deprecated `BRPOPLPUSH`.
- Reliable queue: the consumer moves the message into a *processing* list while fetching
  it, and removes it with `LREM` after processing. An additional client may watch the
  processing list for items that stay too long and push them back to the queue.
- Same source and destination makes a rotation: N workers can cycle a list continuously,
  and an item survives a lost worker because it is still in the list.

## LREM

`LREM key count element` removes matching elements: `count > 0` from head, `< 0` from
tail, `0` all. Returns the number removed; a missing key returns `0`. O(N+M).

## BLPOP details

- Pops from the head of the first non-empty key, in argument order; with all empty it
  blocks until a push or the timeout (seconds, double; `0` forever).
- Several clients blocked on one key are served longest-waiting first.
- Inside `MULTI`/`EXEC` an empty list returns nil immediately, as on timeout.

## Expiring result keys with SET

- `SET key value EX seconds | PX ms | EXAT | PXAT | KEEPTTL`, plus `NX`/`XX` conditions;
  expiry options are mutually exclusive.
- A successful `SET` **discards any previous TTL** unless `KEEPTTL` is given.
- `SET` options can replace `SETNX`, `SETEX`, `PSETEX`, `GETSET`, which may be deprecated.

## Sources (read on 2026-12-06)

- <https://redis.io/docs/latest/commands/lmove/>
- <https://redis.io/docs/latest/commands/blmove/>
- <https://redis.io/docs/latest/commands/rpoplpush/>
- <https://redis.io/docs/latest/commands/lrem/>
- <https://redis.io/docs/latest/commands/blpop/>
- <https://redis.io/docs/latest/commands/set/>
