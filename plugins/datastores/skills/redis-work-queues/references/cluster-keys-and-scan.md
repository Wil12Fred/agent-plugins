# Redis Cluster key slots, KEYS and SCAN

## Hash slots and hash tags

- The key space is split into 16384 slots: `HASH_SLOT = CRC16(key) mod 16384`.
- Hash tag: if a key contains `{`, a `}` after it, and at least one character between the
  first `{` and the first following `}`, only that substring is hashed.
  - `{user1000}.following` and `{user1000}.followers` share a slot.
  - `foo{}{bar}` hashes the whole key (empty first tag).
  - `foo{{bar}}zap` hashes `{bar`; `foo{bar}{zap}` hashes `bar`.
  - A key starting with `{}` is always hashed whole.
- Hash tags exist so that multi-key operations work in a cluster.

## Single-slot commands

- On an open-source cluster, these must have all keys in one slot: `BLMOVE`, `LMOVE`,
  `BLPOP`, `BRPOP`, `BLMPOP`, `LMPOP`, `RPOPLPUSH`, `BRPOPLPUSH`, `RENAME`, `SMOVE`,
  the `*STORE` set and sorted-set commands, `MSETNX`, and (open-source cluster) `DEL`,
  `MSET`, `MGET`, `EXISTS`.
- All keys of a `MULTI`/`EXEC` transaction or a Lua script (`EVAL`/`EVALSHA`) must be in
  one slot.
- Errors: `CROSSSLOT` (keys in different slots), `MOVED`, `TRYAGAIN` (slot migrating;
  multi-key operations on keys split between nodes during resharding).
- `CLUSTER KEYSLOT key` shows the slot of a key.

## KEYS

- O(N) over the whole database. The documentation warns to use extreme care in production,
  that it may ruin performance on large databases, and not to use it in regular application
  code; it suggests `SCAN` or sets.
- On a cluster, `KEYS`, `SCAN` and `DBSIZE` cover the current shard only. A pattern whose
  hash tag implies one slot (e.g. `{a}h*llo`) searches that slot only (Redis 8.0); a
  wildcard before or inside the tag defeats this.

## SCAN

- `SCAN cursor [MATCH pattern] [COUNT n] [TYPE t]`; start at `0`, stop when the returned
  cursor is `0` again.
- A full iteration returns every element present from start to end; never returns one
  absent throughout; may return an element more than once; elements added or removed
  during iteration may or may not appear.
- A call may return zero elements while the cursor is non-zero. `COUNT` is a hint for work
  per call. `MATCH` is applied after retrieval, so sparse patterns give many empty pages.

## Sources (read on 2026-12-06)

- <https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/>
- <https://redis.io/docs/latest/develop/using-commands/multi-key-operations/>
- <https://redis.io/docs/latest/commands/keys/>
- <https://redis.io/docs/latest/commands/scan/>
