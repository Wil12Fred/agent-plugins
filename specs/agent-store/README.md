# One place for state: no product writes files or owns a database

Status: proposal <!-- proposal | approved | in progress | done | postponed -->
Source: the owner, 2026-12-13

## Why

Seven products keep state, each its own way: a JSON file with a lock, one without, a log that grows,
another program's database. So the same fact is kept twice (which session belongs to whom), nothing can
be filtered by project, a backup is five folders, and a product only runs where its files are.

## Scope

- In: the state of `agent-sessions`, `app-channel`, `gateway-chat`, `claude-sessions` and `codex-sessions`;
  `review-monitor` and `model-gateway`, done without a store; which project each record belongs to; moving what exists.
- Out:
  - Files that are the result asked for or a cache: downloads, books, screenshots, API definitions.
  - The conversations Claude Code and Codex write. They are those programs' own.
  - Configuration. It is read, never written, and stays in files.
  - A key per application in `app-channel`, and what a session may read from the disk. Both are needed to
    keep projects apart, and are work of their own.

## The rule

**First, see whether it has to be kept at all.** `review-monitor` did not: it remembers in memory, and only a
caller who wants more names a file (`--state`). Nor did `model-gateway`: hardly anybody read what it wrote.

**What does, a product asks to be kept. It does not know where.** It opens no file to write unless its caller
named it, and imports no database driver.

```
 app-channel ──┐
 gateway-chat ─┼─► agent-sessions ─┐
 claude / codex┘                   │
                                   └─► agent-store ──► a backend, found by entry point
                                        (the port)      (`agent_store.backends`)
```

Only `agent-sessions` uses the store. The others stop having state:

| Product | Today | After |
|---|---|---|
| `agent-sessions` | `items.json`, `alerts.json`, lock files, `caller.key` | items, followed threads, workers, the queue and **the registry of sessions**, in the store; the key is a secret it is given |
| `app-channel` | `sessions.json` per profile | nothing: the registry of `agent-sessions` |
| `gateway-chat` | a file per conversation | **done**: nothing. The application sends what was said before with each message |
| `claude-sessions` | a list of archived ids, and compressed copies | **done**: nothing. It asks the vendor's SDK: archive, unarchive, delete |
| `codex-sessions` | wrote `archived` in Codex's database | **done**: nothing. It asks Codex: `archive`, `unarchive`, `delete` |
| `model-gateway` | `usage.jsonl`, bodies when asked for | **done**: nothing. The daily limit and `usage` went with it |
| `review-monitor` | a file per review | **done**: nothing, or the file its caller names |

## Behaviour

### Added

- **`agent-store`**, a library with a small port. A product gets a store for its own name, and sees no
  other product's records:

  | Operation | For |
  |---|---|
  | `get`, `find(labels, order, limit)`, `delete` | reading one, or those of a project, a profile, a user or a state |
  | `change(key, fn)` | read, change and write as one step: two processes never undo each other |
  | `lock(name, wait)` | one process at a time, as when starting a worker. A process that dies lets go |

  A record is a JSON value with a key, labels to search by, the project it belongs to and, optionally,
  when it expires.

- **Backends are plugins.** `AGENT_STORE_URL` says which one and where; it is a secret and is never shown.
  Unset, a product that needs state **refuses to start, naming the variable**. There is no default, and
  in particular no fallback to a file.
- Two backends: `postgres`, and `memory`, which forgets everything on exit and has to be asked for by name.
- **A registry of sessions** in `agent-sessions`: project, profile, user, engine, model, state, ids. The
  project comes from the projects file, never from who asks. `sessions list` shows those of no
  application by default, and filters with `--project`, `--profile` and `--user`.
- `<product> state import`: today's files into the store. Run twice, it changes nothing. It never
  deletes the files.

### Modified

- The signing key. Before: made on first launch, in a file. After: `AGENT_SESSIONS_CALLER_KEY`. Unset while a
  routes file has `identify`, the start is refused.
- `forget` in `app-channel` removes the conversation wherever the engine keeps it, or says that it could
  not. Today it removes only the link.

### Removed

- The settings that name state files: `state_file`, `ledger_file` and
  `state_dir`. One still set is an error saying so, not silently ignored.

## When the store does not answer

A new way to fail, and the main cost of this. Each product says what it does:

| Product | Starting | Running |
|---|---|---|
| `agent-sessions` | refuses | hands nothing new over, because it could not tell whether it was already sent. What it cannot save waits in memory, as today, and the channel's catch-up recovers what came meanwhile |
| `app-channel` | refuses | `503`, retryable, before the engine is called |

Nothing is ever answered as "there is none" because the store was down.

## Acceptance criteria

- **AC-1** WHEN any of the seven runs, THEN it writes no file its caller did not name and opens no database: a test reads their source
  and fails on either. Reading Codex's database stays allowed, read-only
- **AC-2** WHEN `AGENT_STORE_URL` is unset THEN a product that needs state refuses to start, naming it
- **AC-3** (proposed) WHEN a product other than `agent-store` imports a driver or names a backend THEN
  `make layers` fails
- **AC-4** (proposed) WHEN two processes change the same record at once THEN both changes are kept
- **AC-5** (proposed) WHEN two processes start the same worker THEN one does; when the one holding the lock dies,
  the other can
- **AC-6** (proposed) WHEN a session belongs to a project THEN a search for another project does not return it,
  and asking for it by id answers as if it did not exist
- **AC-7** (proposed) WHEN an item was delivered before the move THEN it is not delivered again after it
- **AC-8** (proposed) WHEN a user of an application had a conversation THEN their next message continues it
- **AC-9** (proposed) WHEN the store stops answering THEN each product does what the table says, and recovers
  without a restart
- **AC-10** (proposed) WHEN a conversation is forgotten THEN its text is gone from the store and from the engine, or
  the answer says what is left
- **AC-11** (proposed) WHEN a backend is added THEN it passes the same tests as the others

## Rules it touches

| Rule | Respected, or exception and why |
|---|---|
| What each package may import | respected: `agent-store` uses `opscore` only |
| Each product is useful alone | respected: only `agent-sessions`, and what runs on it, needs a store. `memory` covers trying it out |
| Refuse rather than guess | respected: no default backend, no silent fallback |
| No names in the repository | respected: projects come from the projects file |

## Steps

Each lands on its own and leaves the services working. `review-monitor`,
`model-gateway`, `codex-sessions`, `claude-sessions`
and `gateway-chat` are done (2026-12-13).

1. `agent-store`: the port, `memory`, `postgres`, and the tests every backend has to pass.
2. The registry in `agent-sessions`; `app-channel` uses it. First, because it settles whose
   each session is.
3. Items, threads, workers, queue and locks of `agent-sessions`, and the signing key. The delicate one: a
   mistake sends old alerts again, so the import is tried on a copy first.
4. The test of AC-1 over all seven.

## Assumptions and open questions

- **[NEEDS CLARIFICATION: is a database server the place?]** State has to be somewhere: with no files and no
  SQLite, that is another program. Proposed: PostgreSQL, on this machine and on no network. It filters, locks and
  changes a record in one step, which are the operations above. Valkey is lighter, but searching by
  label and not losing the last writes are both extra work.
- Assumption: one machine. Several would work with the same store, but nothing here is tested for it.
- Assumption: the store's backup is the owner's, as the files' is today.

## Evidence

| Criterion | Test | Evidence, with its commit |
|---|---|---|
| AC-1 to AC-11 | none yet | none yet |
