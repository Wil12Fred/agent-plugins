# codemap

A JS/TS app's service map and flows, read from its source. Local, static and offline: it reads
files and writes files, sends nothing anywhere, and runs none of the app's code. The one process
it starts is the figure check you configure.

```bash
codemap scan ./my-app -o model.json            # nodes and edges, each with file:line; flows; what was not resolved
codemap mermaid model.json -o map.md           # a flowchart of the map, a sequence diagram per flow
codemap figures model.json -o figures.json     # figure specs, piped through $CODEMAP_FIGURE_CHECK
codemap figures model.json --no-validate       # the same, unchecked, and it says so
codemap cases model.json 'GET /orders/:id'     # a skeleton e2e case table (Markdown; JSON under --json)
codemap --json scan ./my-app                   # --json goes before the subcommand
```

| Command | What it does |
|---|---|
| `scan <dir>` | reads every `.js .jsx .ts .tsx .mjs .cjs` file (not `node_modules`, `dist`, `build`, `coverage`, `.next`, `out`, nor `.d.ts`) and writes the model. `--depth N` (default 6): how many calls deep a flow is followed |
| `mermaid <model>` | Markdown: the map as `flowchart LR`, then one `sequenceDiagram` per flow; a call not followed is a `%%` comment in it |
| `figures <model>` | a JSON array: a `graph` figure of the map, then a `sequence-diagram` figure per flow |
| `cases <model> <flow>` | for a flow named by id (`get-orders-id`) or route (`GET /orders/:id`): one positive case, then for each input absent, null, wrong-domain id and malformed |

A directory that does not exist, or holds no JS/TS source, is refused rather than written as an
empty model, which would read as *this app uses nothing*.

## The model

`nodes` are routes, tables, queues, outside services (by host) and `code` (a function, or a file,
that uses something outside any route: a queue worker, say). Every edge carries `at`
(`file:line`), its `access` (`read`, `write`, `unknown`; `produce`, `consume`; the HTTP method),
`via` (`sql`, `knex`, `typeorm`, `sequelize`, `prisma`, `redis`, `bull`, `axios`, `fetch`, `got`,
`http-service`) and `in`, the function it is in.

A **flow** is a route's handler followed through the functions it calls in the same app, depth
first and in source order: `steps` (each call and effect, with `at`), `effects`, `inputs` (path,
query and body), `unfollowed` (each call it did not follow, with why) and `unresolved` (the places
inside its functions that could not be named). The model and every flow also carry a
`description`: the figure in words, longer than an `alt`, for a book or a reader that does not
see the figure.

**Unresolved is never guessed.** A computed route path, mount prefix, table, queue name or URL is
listed in `unresolved` with `file:line`, why, and what was written. A URL whose host is computed
but whose path is a literal keeps the path (`{process.env.X}/charges`) and is listed too.

## What is extracted

- **Routes.** Express `app|router.get|post|put|patch|delete(path, ...handlers)` on a variable
  made by `express()` or `Router()`, prefixed by `app.use(prefix, router)` across files (a router
  imported by `require` or `import`, mounted in turn, up to 8 hops); an inline handler or one
  named by `name` or `module.name`. Nest `@Controller('x')` (or `{ path: 'x' }`) with
  `@Get/@Post/@Put/@Patch/@Delete/@All('y')`, and `app.setGlobalPrefix('p')`.
- **Tables.** Raw SQL in any string or template that starts like SQL: `FROM`/`JOIN` read,
  `INSERT INTO`/`UPDATE`/`DELETE FROM` write. knex: an instance made by `require('knex')(...)` or
  `knex(...)` (and imported from its file), or a property typed `Knex`; `db('t')`, `.from|table|into('t')`,
  a write when its chain inserts, updates or deletes, a read when it selects or filters, else
  `unknown`. TypeORM `@Entity('t')` (or `{ name: 't' }`) with `@InjectRepository(E)` properties and
  `getRepository(E)` variables. Sequelize `x.define('t', ..., { tableName })`. Prisma
  `prisma.<model>.<op>` (also `this.prisma`, a property typed `PrismaService`/`PrismaClient`):
  the model name, which `@@map` may change.
- **Queues.** Redis `lpush/rpush/publish` produce and `lpop/rpop/brpop/blpop/subscribe` consume,
  with a literal key or channel. Bull/BullMQ `new Queue('x')` and `@InjectQueue('x')` with
  `.add/.addBulk` (produce) and `.process` (consume); `new Worker('x')` and `@Processor('x')`
  consume.
- **Outbound HTTP.** `axios.<verb>(url)`, `axios({ url, method })`, an `axios.create({ baseURL })`
  instance, `fetch(url, { method })` (GET when none is given), `got(url)`/`got.<verb>`, and a Nest
  property typed `HttpService`; literal or template URLs.
- **Calls a flow follows.** A bare call to a function of the same file or imported from the app,
  `this.m()`, `this.prop.m()` where the property's type is a class of the app (or the method name
  is unique in it), and `module.fn()` on a module imported from the app.

## What is known not to be

- It is a scanner, not a parser: comments, strings, templates and regex literals are masked by a
  small hand-written tokenizer, and the rest is patterns. Code that builds names at run time,
  indirection through containers or dependency injection by token, decorators of its own, and
  calls through callbacks or variables are not followed; each that looks like the app's own is in
  `unfollowed`.
- `router.route('/x').get(...)`, routers made by a factory function, Fastify, Koa, Hapi,
  GraphQL resolvers and Nest's `RouterModule` paths are not read. Nest `@Version` is ignored.
- TypeScript path aliases (`@app/...`) are treated as packages, so a call through one is
  *outside this app*.
- A knex transaction (`trx('t')`), TypeORM's query builder, `Model.init` in Sequelize, Prisma's
  `$queryRaw` (its SQL is read as a string) and ioredis' uppercase commands are not tables or
  queues.
- An Express handler's inputs are read from the handler's own body only: `req` passed on to another
  function is not followed for inputs.
- The case table is a skeleton: its expected results say what to confirm, because the source does
  not say what the app answers.

## Figures

Each figure has `kind`, `title`, its kind's keys, `alt` and `caption`. A `graph` has `nodes`
(`id`, `label`), `edges` (`from`, `to`, `weight`: the accesses) and `directed`; a
`sequence-diagram` has `participants`, `messages` (`from`, `to`, `sent`, `label`, `style`), and
`events` for a step inside one participant. They are kept within labels of 80 characters, 40
nodes, 8 participants and 60 messages: the most connected nodes are kept, a long flow folds the
functions after its handler into one participant and then what it reaches by kind, and the
caption says what was left out or folded. `alt` is at most 300 characters and is checked every
time, `--no-validate` or not.

Whether a figure is valid for the place it goes is decided by that place's own validator, not
here:

| Setting | Variable | Default | |
|---|---|---|---|
| `--figure-check` | `CODEMAP_FIGURE_CHECK` | none: refused | a shell command that reads the JSON array on stdin and exits 0 when every figure is valid |

Exit 0 is valid; another exit is an error showing the command's stderr. Unset or empty, `codemap
figures` refuses with a `ConfigError` naming the variable; `--no-validate` writes the figures
unchecked and says so, in the envelope (`"validated": false`) and on stderr. The `.env` of the
directory it runs from is read. A validator that checks the drawing alone, without `alt` and
`caption`, is given them removed by its command, for instance with `jq 'map(del(.alt, .caption))'`.

## Tests

46: the tokenizer (comments, strings, regex literals, nested templates); each extractor against an
invented Express shop and Nest order service in `tests/fixtures` and against apps written inline,
each with a control; what is unresolved rather than guessed; flows across files, the depth limit,
an ambiguous method left unfollowed; that every edge's `file:line` is the line that shows it;
Mermaid, figures (bounds, folding, alt), cases; the command's envelope, its refusals and the
figure check it pipes to; and that no module imports a network client.
