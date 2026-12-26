# Design pattern catalog

A reference, not a textbook. Each entry answers seven questions in the same
order, so an agent can jump straight to the one it needs:

- **Problem** — what goes wrong without it.
- **Needed when** — the signal in the code or the task that says *use it now*.
- **Not when** — the signal that it would be over-engineering. Read this one
  first; most of the damage done with patterns is done by applying one too early.
- **Shape** — the smallest Python and TypeScript form that is still the pattern.
- **Testing** — what the pattern changes about how the code is tested.
- **Replaces** — the anti-pattern it removes. If you cannot point at that
  anti-pattern in the code in front of you, you probably do not need the entry.
- **Source** — one public, authoritative reference.
- **Further reading** — where a book explains the subject (through any `books` server);
  optional, never a step.

The default profile (`default-profile.md`) links to these entries by anchor; a
project profile may tighten or relax them.

Further reading on the signals of a pattern applied too early: book `programming-paradigms`
§19.5, through any `books` server. Not needed to use this catalog.

## Index

| Group | Entries |
|---|---|
| Principles | [srp](#srp) · [ocp](#ocp) · [lsp](#lsp) · [isp](#isp) · [dip](#dip) · [yagni-kiss-dry](#yagni-kiss-dry) · [composition](#composition) · [size-cohesion](#size-cohesion) |
| Boundaries | [di-boundaries](#di-boundaries) · [ports-adapters](#ports-adapters) · [adapter](#adapter) · [facade](#facade) · [interface-rule](#interface-rule) |
| Structure | [layering](#layering) · [repository](#repository) · [strategy](#strategy) · [factory](#factory) · [command](#command) · [builder](#builder) · [observer](#observer) |
| Data and errors | [value-object](#value-object) · [result-vs-exceptions](#result-vs-exceptions) · [fail-fast-config](#fail-fast-config) · [boundary-errors](#boundary-errors) |
| I/O | [retry-idempotency](#retry-idempotency) · [resource-lifetime](#resource-lifetime) |
| Testing | [test-doubles](#test-doubles) · [test-names](#test-names) · [mutation-proof](#mutation-proof) |

---

## Principles

<a id="srp"></a>
### S — Single responsibility

- **Problem.** One unit changes for several unrelated reasons, so every change
  risks the others and every test needs every collaborator.
- **Needed when.** You can name two *actors* (people or systems) who would ask
  for changes to this unit for different reasons; the unit's description needs
  "and"; its imports span HTTP, SQL and formatting at once.
- **Not when.** The "two responsibilities" always change together. Splitting
  them produces two files that are edited in every commit — that is one
  responsibility spelled twice.
- **Shape.** Separate *deciding* from *doing* from *presenting*.

  ```python
  def overdue(invoices: list[Invoice], today: date) -> list[Invoice]: ...   # decide
  def fetch_invoices(repo: InvoiceRepo) -> list[Invoice]: ...                # do
  def render(invoices: list[Invoice]) -> str: ...                            # present
  ```
  ```ts
  export const overdue = (xs: readonly Invoice[], today: Date): Invoice[] => ...;
  export const render = (xs: readonly Invoice[]): string => ...;
  ```
- **Testing.** The decision becomes a pure function, testable with literals and
  no doubles.
- **Replaces.** The god function that fetches, decides and prints, tested only
  end to end.
- **Source.** <https://blog.cleancoder.com/uncle-bob/2014/05/08/SingleReponsibilityPrinciple.html>
- **Further reading.** book `programming-paradigms` §9.2.1, through any `books` server.

<a id="ocp"></a>
### O — Open/closed

- **Problem.** Adding a variant means editing a long `if/elif` chain that
  already works, and each edit can break an existing branch.
- **Needed when.** The **third** variant arrives (see
  [rule of three](#yagni-kiss-dry)) and variants are added more often than the
  dispatch logic changes.
- **Not when.** There are two variants, or the set is closed by the domain
  (a boolean, the four HTTP methods you support). A `match` over a closed enum
  with exhaustiveness checking is *more* open/closed-safe than a plugin registry.
- **Shape.** A table or a [strategy](#strategy) keyed by variant.

  ```python
  EXPORTERS: dict[str, Callable[[Report], bytes]] = {"csv": to_csv, "json": to_json}
  ```
  ```ts
  const exporters: Record<Format, (r: Report) => Uint8Array> = { csv: toCsv, json: toJson };
  ```
- **Testing.** Each variant is tested alone; one test asserts the table covers
  every declared variant.
- **Replaces.** Shotgun edits to a dispatch chain.
- **Source.** <https://blog.cleancoder.com/uncle-bob/2014/05/12/TheOpenClosedPrinciple.html>
- **Further reading.** book `programming-paradigms` §9.2.2, through any `books` server.

<a id="lsp"></a>
### L — Liskov substitution

- **Problem.** A subtype or alternative implementation is accepted by the type
  checker and then breaks callers at run time.
- **Needed when.** You write a second implementation of an interface, or a
  subclass that overrides a method.
- **Not when.** Never "not" — but it is a *check*, not a structure. It costs
  nothing to apply.
- **Rule.** An implementation may not demand more (stronger preconditions,
  extra required config) or promise less (weaker postconditions, new exceptions
  the caller does not expect) than the contract it implements. An override that
  raises `NotImplementedError` violates it.
- **Shape.** Write the contract test once and run it against every implementation.

  ```python
  @pytest.mark.parametrize("store", [MemoryStore(), SqliteStore(":memory:")])
  def test_a_saved_item_is_returned_by_get(store: Store) -> None: ...
  ```
  ```ts
  describe.each([new MemoryStore(), new SqliteStore(":memory:")])("%o", (store) => { ... });
  ```
- **Testing.** One shared contract suite; the in-memory fake must pass it too,
  or it is lying to every test that uses it.
- **Replaces.** `isinstance` checks in callers to work around one implementation.
- **Source.** <https://doi.org/10.1145/197320.197383>
- **Further reading.** book `programming-paradigms` §9.3, through any `books` server.

<a id="isp"></a>
### I — Interface segregation

- **Problem.** A caller depends on a wide interface and must fake twenty
  methods to test a function that uses two.
- **Needed when.** A test double has methods that raise "not used"; a consumer
  uses a small, stable subset of a large client.
- **Not when.** The interface has one consumer and every method is used by it.
- **Shape.** Declare the narrow interface **at the consumer**, not at the provider.

  ```python
  class ReadsUsers(Protocol):
      def get(self, user_id: str) -> User | None: ...
  ```
  ```ts
  type ReadsUsers = Pick<UserClient, "get">;
  ```
- **Testing.** Doubles shrink to the methods the code actually calls.
- **Replaces.** Fat mocks; "interface per class" that mirrors every method.
- **Source.** <https://en.wikipedia.org/wiki/Interface_segregation_principle>
- **Further reading.** book `programming-paradigms` §9.4.1, through any `books` server.

<a id="dip"></a>
### D — Dependency inversion

- **Problem.** Domain logic imports an HTTP library, a driver or a filesystem
  call directly, so it cannot be tested or reused without them.
- **Needed when.** A module that decides things also imports an I/O library.
- **Not when.** The module *is* the I/O edge (the adapter itself), or a script
  whose whole job is one call.
- **Shape.** The domain names what it needs; the edge provides it. See
  [di-boundaries](#di-boundaries) for the mechanics.
- **Testing.** Domain tests run with no network, no database, no clock.
- **Replaces.** `requests.get` / `fetch` in the middle of business rules.
- **Source.** <https://martinfowler.com/articles/dipInTheWild.html>
- **Further reading.** book `programming-paradigms` §9.4.2, through any `books` server.

<a id="yagni-kiss-dry"></a>
### YAGNI, KISS, DRY — and the rule of three

- **Problem.** Two opposite failures: speculative abstraction (YAGNI/KISS) and
  copy-paste drift (DRY).
- **Needed when.** *DRY:* the **third** copy of the same knowledge appears, or
  two copies have already diverged by accident. *YAGNI:* a parameter, hook,
  interface or config option exists that no caller uses.
- **Not when.** Two snippets *look* alike but encode different rules that will
  change for different reasons. Merging them couples two decisions; that is
  worse than the duplication.
- **Rule.** Write it once. Copy it the second time and note the copy. Extract on
  the third, when you can see what actually varies. DRY is about *knowledge*
  (one rule, one place), not about *characters*.
- **Shape.** No code shape; it is a timing rule for every other entry here.
- **Testing.** An extracted helper gets its own tests; the callers keep one
  test each proving they use it.
- **Replaces.** Premature frameworks; and on the other side, fixes applied to
  one copy of a duplicated rule.
- **Source.** <https://martinfowler.com/bliki/Yagni.html> · <https://en.wikipedia.org/wiki/Rule_of_three_(computer_programming)>
- **Further reading.** book `software-engineering` §9.1.3 and book `programming-paradigms` §19.5.1, through any `books` server.

<a id="composition"></a>
### Composition over inheritance

- **Problem.** Behaviour is shared by subclassing, so a change to the base class
  ripples into every subclass, and combinations multiply (`CachedRetryingClient`).
- **Needed when.** You want to reuse behaviour, not to declare an "is-a"
  relationship that callers rely on; or you need to combine two behaviours.
- **Not when.** A framework requires subclassing (a test case base, an ORM
  model), or a closed, shallow hierarchy models a real taxonomy. Keep it one
  level deep.
- **Shape.** Hold the collaborator; delegate to it.

  ```python
  @dataclass(frozen=True)
  class RetryingClient:
      inner: Client
      policy: RetryPolicy
      def get(self, url: str) -> Response: return self.policy.run(lambda: self.inner.get(url))
  ```
  ```ts
  const retrying = (inner: Client, policy: RetryPolicy): Client => ({
    get: (url) => policy.run(() => inner.get(url)),
  });
  ```
- **Testing.** Each wrapper is tested around a fake `inner`.
- **Replaces.** Deep hierarchies; `super()` chains whose order matters.
- **Source.** <https://en.wikipedia.org/wiki/Composition_over_inheritance>
- **Further reading.** book `programming-paradigms` §9.1, through any `books` server.

<a id="size-cohesion"></a>
### Module and function size, cohesion

- **Problem.** Large units hide several responsibilities; tiny units scatter one
  responsibility across many files. Both make a change harder to see.
- **Needed when.** A function needs a comment per block to be followed; a module
  is past the profile's soft limit; a file's sections import disjoint sets of
  dependencies.
- **Not when.** The length is a flat table, a list of declarations or generated
  code. Do not split a long `match` over a closed enum into one file per case.
- **Rule.** Prefer *deep* modules — a small interface over substantial
  behaviour — to many shallow ones. Split on cohesion (what changes together),
  never on line count alone; the limit is the prompt to look, not the reason to cut.
- **Testing.** Each extracted unit should be testable without the others; if it
  is not, the split was along the wrong line.
- **Replaces.** 2,000-line modules; and the opposite, a class per three lines.
- **Source.** <https://web.stanford.edu/~ouster/cgi-bin/book.php>
- **Further reading.** book `software-engineering` §9.2.2, through any `books` server.

---

## Boundaries

<a id="di-boundaries"></a>
### Dependency injection at boundaries

- **Problem.** Code reaches out to the world directly — network, database,
  current time, randomness, filesystem — so its tests are slow, flaky or
  impossible, and its behaviour depends on where it runs.
- **Needed when.** The unit touches any of the five: **HTTP transport, DB
  connection, clock, random source, filesystem root.** These are the ones that
  make tests non-deterministic.
- **Not when.** Pure computation; or a value that never varies between test and
  production (a constant, a math function). Do not inject `len`.
- **Shape.** Constructor or parameter injection with the real thing wired once,
  at the entry point. No container is needed below a few dozen services.

  ```python
  @dataclass(frozen=True)
  class Expirer:
      store: SessionStore
      now: Callable[[], datetime]          # inject the clock, not datetime.now()
      def run(self) -> int: return self.store.delete_older_than(self.now() - TTL)

  def main() -> None:                      # composition root
      Expirer(store=SqlSessionStore(connect(env("DB_URL"))), now=lambda: datetime.now(UTC)).run()
  ```
  ```ts
  export const makeExpirer = (deps: { store: SessionStore; now: () => Date }) => ({
    run: () => deps.store.deleteOlderThan(new Date(deps.now().getTime() - TTL_MS)),
  });
  ```
  For HTTP, inject the *transport* (`httpx.MockTransport`, a `fetch`
  implementation) rather than mocking the client library's internals.
- **Testing.** Fixed clock, seeded random, in-memory store, `tmp_path` root,
  mock transport. Tests become deterministic by construction.
- **Replaces.** `patch("module.datetime")`, monkey-patching globals, tests that
  pass only before midnight.
- **Source.** <https://martinfowler.com/articles/injection.html>
- **Further reading.** book `programming-paradigms` §9.4.2, through any `books` server.

<a id="ports-adapters"></a>
### Ports and adapters (hexagonal)

- **Problem.** The domain is shaped by whichever external API it talks to, so
  replacing the vendor, or testing without it, means rewriting business logic.
- **Needed when.** There is a real external system (third-party API, queue,
  database) **and** domain logic worth protecting from it.
- **Not when.** A thin script or CRUD passthrough with no rules of its own —
  the port would mirror the API one-to-one and add nothing.
- **Shape.** A *port* is an interface in the domain's vocabulary; an *adapter*
  translates it to one technology.

  ```python
  class PaymentGateway(Protocol):                        # port: domain words
      def charge(self, amount: Money, token: str) -> ChargeResult: ...

  class HttpPaymentGateway:                              # adapter: one vendor
      def __init__(self, client: httpx.Client) -> None: self._c = client
      def charge(self, amount: Money, token: str) -> ChargeResult: ...
  ```
  ```ts
  export interface PaymentGateway { charge(amount: Money, token: string): Promise<ChargeResult>; }
  ```
- **Testing.** Domain tests use a fake port; each adapter gets a small contract
  suite against a recorded or mocked transport.
- **Replaces.** Vendor response dicts flowing through the whole codebase.
- **Source.** <https://alistair.cockburn.us/hexagonal-architecture/>
- **Further reading.** book `software-engineering` §16.1.1, through any `books` server.

<a id="adapter"></a>
### Adapter

- **Problem.** An existing component has the right behaviour behind the wrong
  interface.
- **Needed when.** You must call a library or API whose shape differs from the
  port you already have, and you cannot change either.
- **Not when.** You own both sides — change one instead.
- **Shape.** A class or function that converts calls and data at the edge, and
  nothing else: no business rules inside an adapter.

  ```python
  def to_domain(raw: dict[str, object]) -> Customer:
      return Customer(id=str(raw["id"]), email=Email.parse(str(raw["email"])))
  ```
  ```ts
  export const toDomain = (raw: ApiCustomer): Customer => ({ id: raw.id, email: parseEmail(raw.email) });
  ```
- **Testing.** Table tests from recorded raw payloads to domain values,
  including the malformed ones.
- **Replaces.** `raw["data"]["items"][0]["attrs"]` repeated at every call site.
- **Source.** <https://refactoring.guru/design-patterns/adapter>
- **Further reading.** book `programming-paradigms` §19.3.1, through any `books` server.

<a id="facade"></a>
### Facade

- **Problem.** Callers must orchestrate several calls of a complex subsystem in
  the right order to do one thing.
- **Needed when.** The same multi-step sequence against a subsystem appears in
  two or more callers, or the subsystem's ordering rules are easy to get wrong.
- **Not when.** It would forward one call to one call — that is an alias, and an
  extra layer to read through.
- **Shape.** One method per *use*, hiding the sequence.

  ```python
  class Storage:
      def publish(self, name: str, data: bytes) -> Url:
          key = self._upload(name, data); self._set_public(key); return self._url(key)
  ```
  ```ts
  export const publish = async (name: string, data: Uint8Array): Promise<URL> => { ... };
  ```
- **Testing.** Test the facade against fakes of the subsystem; callers mock only
  the facade.
- **Replaces.** Copy-pasted multi-step client choreography.
- **Source.** <https://refactoring.guru/design-patterns/facade>
- **Further reading.** book `programming-paradigms` §19.3.4, through any `books` server.

<a id="interface-rule"></a>
### When to introduce an interface (Protocol)

- **Problem.** Interfaces created "for flexibility" mirror a single class and
  double the places to edit; interfaces missing where they are needed force
  monkey-patching in tests.
- **Rule.** Introduce a `Protocol` / `interface` when, and only when, there is a
  **second implementation or a test double** that needs it. A test double counts:
  that is usually the first reason.
- **Needed when.** A test needs a fake; a second backend exists or is in this
  change; the consumer must not import the provider's module (layering).
- **Not when.** One implementation and its tests use the real thing cheaply.
  Do not create `IFooService` beside `FooService` by habit.
- **Shape.** Structural, declared by the consumer.

  ```python
  class Clock(Protocol):
      def now(self) -> datetime: ...
  ```
  ```ts
  export interface Clock { now(): Date; }
  ```
  Prefer `typing.Protocol` over `abc.ABC` in Python: implementations need not
  import or inherit it.
- **Testing.** The fake implements the Protocol; the type checker proves it
  conforms, the [contract suite](#lsp) proves it behaves.
- **Replaces.** `unittest.mock.patch` of a concrete import path.
- **Source.** <https://peps.python.org/pep-0544/>

---

## Structure

<a id="layering"></a>
### Thin entry point → service layer → repository

- **Problem.** Business rules live in HTTP handlers or CLI commands, so they are
  duplicated across entry points and testable only through them.
- **Needed when.** Anything has more than one entry point (CLI and HTTP, HTTP
  and a job), or a handler contains a rule a test would want to check alone.
- **Not when.** A single-purpose script under ~50 lines. Three layers around one
  `SELECT` is ceremony.
- **Rule.** The entry point (controller, CLI command, job handler) **parses
  input, calls one service function, renders the result** — nothing else. The
  service holds the rules and transactions. The [repository](#repository) holds
  persistence. Dependencies point inward: an entry point never imports a
  repository directly.
- **Shape.**

  ```python
  @app.command()
  def expire(days: int, dry_run: bool = True) -> None:        # parse + delegate + render
      result = services.expire_sessions(repo(), days=days, dry_run=dry_run)
      typer.echo(render(result))
  ```
  ```ts
  router.post("/expire", async (req, res) => {
    const input = ExpireInput.parse(req.body);                 // parse
    res.json(await expireSessions(deps, input));               // delegate + render
  });
  ```
- **Testing.** Service tests with a fake repository carry the rules; entry-point
  tests are few and only check parsing and wiring.
- **Replaces.** Fat controllers; a repository injected into a controller.
- **Source.** <https://martinfowler.com/eaaCatalog/serviceLayer.html> · <https://martinfowler.com/bliki/HumbleObject.html>
- **Further reading.** book `software-engineering` §16.1.2, through any `books` server.

<a id="repository"></a>
### Repository

- **Problem.** SQL or ORM calls are scattered, so a schema change touches every
  feature, and rules cannot be tested without a database.
- **Needed when.** Domain code needs persistence and has rules worth testing
  without it; the same query appears in two places.
- **Not when.** A reporting script whose whole job *is* one query.
- **Shape.** Collection-like methods in domain terms, returning domain values.

  ```python
  class SessionRepo(Protocol):
      def older_than(self, cutoff: datetime) -> list[Session]: ...
      def delete(self, ids: Sequence[str]) -> int: ...
  ```
  ```ts
  export interface SessionRepo { olderThan(cutoff: Date): Promise<Session[]>; delete(ids: readonly string[]): Promise<number>; }
  ```
- **Testing.** An in-memory implementation for service tests; the SQL
  implementation gets integration tests against a real (disposable) database,
  run through the same [contract suite](#lsp).
- **Replaces.** Raw cursors in services; ORM objects leaking into responses.
- **Source.** <https://martinfowler.com/eaaCatalog/repository.html>
- **Further reading.** book `software-engineering` §21.2.2, through any `books` server.

<a id="strategy"></a>
### Strategy

- **Problem.** An algorithm varies by context and the variation is buried in
  conditionals.
- **Needed when.** Two or more interchangeable algorithms are selected at run
  time (pricing rules, output formats, retry policies), and a third is plausible.
- **Not when.** A single boolean flag; or the variants share nothing but a name.
- **Shape.** In both languages a function type is usually enough; a class only
  when the strategy carries configuration.

  ```python
  Pricing = Callable[[Cart], Money]
  def checkout(cart: Cart, pricing: Pricing) -> Money: return pricing(cart)
  ```
  ```ts
  type Pricing = (cart: Cart) => Money;
  ```
- **Testing.** Each strategy tested alone; the consumer tested with a trivial one.
- **Replaces.** `if kind == "a": ... elif kind == "b": ...` repeated in several
  functions.
- **Source.** <https://refactoring.guru/design-patterns/strategy>
- **Further reading.** book `programming-paradigms` §19.4.1, through any `books` server.

<a id="factory"></a>
### Factory (and when a plain function suffices)

- **Problem.** Construction is complex or conditional, and callers repeat it.
- **Needed when.** Choosing *which* implementation to build depends on config,
  and that choice must happen in exactly one place (the composition root).
- **Not when.** Construction is one call with arguments. A named function
  (`from_env()`, `classmethod` constructor) is a factory; a `FooFactory` class
  with one method is not an improvement on it.
- **Shape.**

  ```python
  def make_store(cfg: Config) -> Store:
      match cfg.store:
          case "memory": return MemoryStore()
          case "sqlite": return SqliteStore(cfg.require("STORE_PATH"))
  ```
  ```ts
  export const makeStore = (cfg: Config): Store => cfg.store === "memory" ? new MemoryStore() : new SqliteStore(cfg.require("STORE_PATH"));
  ```
- **Testing.** One test per branch, plus one that an unknown kind is refused.
- **Replaces.** Construction logic duplicated across entry points.
- **Source.** <https://refactoring.guru/design-patterns/factory-method>
- **Further reading.** book `programming-paradigms` §19.2.1, through any `books` server.

<a id="command"></a>
### Command, and guarded writes (dry-run / confirm)

- **Problem.** A destructive operation runs the moment it is called, so there is
  no way to see what it will do, and nothing stops it being run by accident.
- **Needed when.** The operation writes to shared or production state, deletes,
  sends messages, or charges money.
- **Not when.** Local, reversible, cheap operations (writing a cache file).
- **Rule.** Separate **plan** from **apply**. Planning is pure and returns a
  value describing the change; applying requires an explicit confirmation flag.
  The *default is the dry run*. Applying re-reads and verifies the result.
- **Shape.**

  ```python
  @dataclass(frozen=True)
  class DeletePlan:
      ids: tuple[str, ...]

  def plan_delete(repo: SessionRepo, cutoff: datetime) -> DeletePlan: ...
  def apply(repo: SessionRepo, plan: DeletePlan, *, confirm: bool) -> int:
      if not confirm:
          raise ConfirmationRequired(f"would delete {len(plan.ids)} rows; pass --confirm")
      return repo.delete(plan.ids)
  ```
  ```ts
  export function apply(repo: SessionRepo, plan: DeletePlan, opts: { confirm: boolean }): Promise<number> {
    if (!opts.confirm) throw new ConfirmationRequired(`would delete ${plan.ids.length} rows`);
    return repo.delete(plan.ids);
  }
  ```
- **Testing.** Assert the plan for given inputs; assert that apply **refuses**
  without the flag (and, as the control, succeeds with it).
- **Replaces.** `--yes` flags defaulting to true; scripts that write on first run.
- **Source.** <https://refactoring.guru/design-patterns/command>
- **Further reading.** book `programming-paradigms` §19.4.3, through any `books` server.

<a id="builder"></a>
### Builder (mostly: when not)

- **Problem.** Constructing an object takes many optional steps in an order.
- **Needed when.** Construction is genuinely incremental and order-dependent
  (a query assembled from optional clauses, a document assembled in parts), or
  the target must be validated only once complete.
- **Not when.** The object just has many optional fields. In Python, keyword
  arguments with defaults on a frozen dataclass; in TypeScript, an options
  object. Both are a builder already.
- **Shape (the usual right answer).**

  ```python
  @dataclass(frozen=True)
  class Request:
      url: str
      timeout_s: float = 10.0
      headers: Mapping[str, str] = field(default_factory=dict)
  ```
  ```ts
  type RequestOpts = { url: string; timeoutMs?: number; headers?: Readonly<Record<string, string>> };
  ```
- **Testing.** Nothing special; a real builder needs a test that an incomplete
  build is refused.
- **Replaces.** Telescoping constructors — which keyword arguments already solved.
- **Source.** <https://refactoring.guru/design-patterns/builder>
- **Further reading.** book `programming-paradigms` §19.2.2, through any `books` server.

<a id="observer"></a>
### Observer / events (mostly: when not)

- **Problem.** One change must trigger reactions in parts of the system that the
  changer must not know about.
- **Needed when.** Several independent consumers react to the same occurrence,
  consumers are added without touching the producer, and ordering between them
  does not matter.
- **Not when.** There is one consumer — call it. Not when the reactions must
  succeed or fail together with the change — events hide that coupling and turn
  a stack trace into a mystery. Not across a process boundary without a durable
  queue: an in-memory event is lost on crash.
- **Shape.**

  ```python
  Listener = Callable[[OrderPlaced], None]
  class Bus:
      def __init__(self) -> None: self._ls: list[Listener] = []
      def on(self, fn: Listener) -> None: self._ls.append(fn)
      def emit(self, e: OrderPlaced) -> None:
          for fn in self._ls: fn(e)
  ```
  ```ts
  const target = new EventTarget(); target.addEventListener("order-placed", handler);
  ```
- **Testing.** Producer tests assert the emitted event; listener tests call the
  listener directly. One wiring test checks the subscription exists — the
  failure mode is a listener nobody registered.
- **Replaces.** A producer importing every consumer.
- **Source.** <https://refactoring.guru/design-patterns/observer>
- **Further reading.** book `programming-paradigms` §19.4.2, through any `books` server.

---

## Data and errors

<a id="value-object"></a>
### Value object / immutable data

- **Problem.** Mutable data passed between layers is changed by one and
  surprises another; primitives (`str` for email, `float` for money) carry no
  validation and are mixed up.
- **Needed when.** Data crosses a layer or a thread; a primitive has rules
  (format, range, currency); two values of the same primitive type can be
  swapped by mistake.
- **Not when.** A local accumulator inside one function.
- **Shape.** Frozen, validated at construction, equal by value.

  ```python
  @dataclass(frozen=True, slots=True)
  class Money:
      cents: int
      currency: str
      def __post_init__(self) -> None:
          if len(self.currency) != 3: raise ValueError(f"currency must be ISO-4217, got {self.currency!r}")
  ```
  ```ts
  export type Money = Readonly<{ cents: number; currency: CurrencyCode }>;
  export const money = (cents: number, currency: string): Money => { /* validate */ return Object.freeze({ cents, currency: currency as CurrencyCode }); };
  ```
  Use `tuple`/`frozenset`/`Mapping` for collections in Python;
  `readonly T[]` / `ReadonlyArray` in TypeScript.
- **Testing.** Construction tests for each rule (one valid control); equality is
  free.
- **Replaces.** Dicts passed through five functions; "primitive obsession".
- **Source.** <https://martinfowler.com/bliki/ValueObject.html>
- **Further reading.** book `software-engineering` §21.1.1, through any `books` server.

<a id="result-vs-exceptions"></a>
### Result values versus exceptions

- **Problem.** Expected outcomes are thrown as exceptions and swallowed far
  away, or unexpected failures are returned as values and ignored.
- **Rule.** **Expected, recoverable outcomes the caller must handle** (not found,
  validation failed, declined) are part of the return type: `T | None`, a small
  union, or a `Result`. **Bugs and broken environments** (missing config,
  invariant violated, network down after retries) raise. Never return `None`
  for "something went wrong" — that is a third meaning crammed into "absent".
- **Needed when.** A caller must branch on the outcome; the outcome is common.
- **Not when.** The language and codebase idiom is exceptions and the case is
  rare — a `Result` type in one Python module among exception-based ones is a
  dialect.
- **Shape.**

  ```python
  @dataclass(frozen=True)
  class Declined: reason: str
  def charge(...) -> Receipt | Declined: ...
  ```
  ```ts
  type ChargeResult = { ok: true; receipt: Receipt } | { ok: false; reason: "declined" | "expired" };
  ```
- **Testing.** Every variant of the union has a test; the type checker forces
  callers to handle each.
- **Replaces.** `except Exception: return None`; error codes in strings.
- **Source.** <https://doc.rust-lang.org/book/ch09-00-error-handling.html>
- **Further reading.** book `programming-paradigms` §13.1.3, through any `books` server.

<a id="fail-fast-config"></a>
### Fail fast; refuse rather than guess (three-state configuration)

- **Problem.** A missing setting is replaced by a default, and the program
  produces a plausible wrong answer instead of an error. An empty filter that
  matches nothing reads exactly like "there was nothing to find".
- **Rule.** No default host, account, project, cluster, credential or scope in
  code. Read it from configuration and **raise at startup naming the variable
  that fixes it**. Where "no scope" is a real mode, keep three states:

  | Value | Meaning |
  |---|---|
  | `None` (unset) | refuse — raise a configuration error naming the variable |
  | `""` (set, empty) | deliberately everything / no filter |
  | `"x"` | that value |

  Collapsing `None` and `""` turns a deliberate opt-out into an accident the day
  the configured value goes missing.
- **Needed when.** Any value that differs between environments or users.
- **Not when.** True universal constants (a protocol's default port in a parser,
  a timeout with a documented rationale).
- **Shape.**

  ```python
  def require(name: str) -> str:
      value = os.environ.get(name)
      if value is None:
          raise ConfigError(f"{name} is not set; export it or add it to .env")
      return value
  ```
  ```ts
  export function require(name: string): string {
    const v = process.env[name];
    if (v === undefined) throw new ConfigError(`${name} is not set; export it or add it to .env`);
    return v;
  }
  ```
  Read once at the entry point and pass the value down — do not read the
  environment inside a function's default argument (it is bound at definition
  time in Python and never re-read).
- **Testing.** Three tests: unset refuses (and the message names the variable),
  empty means all, a value filters.
- **Replaces.** `os.environ.get("HOST", "prod.example")`.
- **Source.** <https://martinfowler.com/ieeeSoftware/failFast.pdf> · <https://12factor.net/config>
- **Further reading.** book `software-engineering` §21.2.1, through any `books` server.

<a id="boundary-errors"></a>
### Error handling at boundaries (parse, do not validate)

- **Problem.** Untrusted input is checked in many places, or nowhere, and
  internal code is defensive about values that cannot be wrong.
- **Rule.** At each boundary (HTTP request, CLI argument, file, queue message,
  third-party response), **parse** the input into a domain type once, rejecting
  it with an actionable message. Inside, trust the types. Translate low-level
  exceptions into domain errors at the adapter; translate domain errors into
  exit codes or HTTP statuses at the entry point. Never let a stack trace be the
  user's error message, and never catch-and-ignore.
- **Needed when.** Any data enters from outside the process.
- **Not when.** Internal calls between already-typed functions — re-validating
  there is noise that hides the real checks.
- **Shape.**

  ```python
  try:
      resp = self._c.get(url)
  except httpx.TimeoutException as e:
      raise UpstreamUnavailable(f"{url} timed out") from e     # keep the cause
  ```
  ```ts
  const input = Schema.safeParse(req.body);
  if (!input.success) return res.status(400).json({ error: input.error.issues });
  ```
- **Testing.** Malformed-input tests at the boundary; an adapter test that a
  transport error becomes the domain error with the cause attached.
- **Replaces.** `except Exception: pass`; `if x is not None` scattered through
  core logic.
- **Source.** <https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/>
- **Further reading.** book `software-engineering` §21.1.2, through any `books` server.

---

## I/O

<a id="retry-idempotency"></a>
### Retry, backoff and idempotency

- **Problem.** Transient failures fail the whole operation; or retries duplicate
  a side effect (two charges, two emails); or synchronized retries amplify an
  outage.
- **Rule.** Retry **only idempotent operations** — reads, `PUT`/`DELETE` by key,
  or writes carrying an idempotency key the server honours. Use capped
  exponential backoff with jitter, a bounded attempt count, and retry only
  errors that are transient (timeouts, connection resets, 429, 503) — never 4xx
  validation errors. Every network call has a timeout.
- **Needed when.** The call crosses a network.
- **Not when.** The operation is not idempotent and has no idempotency key —
  then the right fix is the key, not the retry. Not inside a layer that already
  retries (retries multiply: 3 × 3 × 3 = 27).
- **Shape.**

  ```python
  def with_retry(fn: Callable[[], T], *, attempts: int = 4, base_s: float = 0.2,
                 sleep: Callable[[float], None] = time.sleep, rand: Callable[[], float] = random.random) -> T:
      for i in range(attempts):
          try:
              return fn()
          except TransientError:
              if i == attempts - 1: raise
              sleep(min(5.0, base_s * 2**i) * rand())       # full jitter
      raise AssertionError("unreachable")
  ```
  ```ts
  await fetch(url, { method: "POST", headers: { "Idempotency-Key": key }, signal: AbortSignal.timeout(10_000) });
  ```
- **Testing.** Inject `sleep` and `rand`; assert attempt count, that a
  non-transient error is **not** retried, and that the last error propagates.
- **Replaces.** `while True: try ... except: continue`; retries on `POST`.
- **Source.** <https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2> · <https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/>
- **Further reading.** book `web-back-end` §17.2 and book `software-engineering` §16.2.4, through any `books` server.

<a id="resource-lifetime"></a>
### Context managers and resource lifetime

- **Problem.** Connections, files, locks, temp directories and subprocesses leak
  on the error path.
- **Needed when.** Anything must be released: closed, unlocked, deleted, killed.
- **Not when.** Objects with no external resource.
- **Rule.** Acquire and release in one construct; the owner that opens is the
  owner that closes. Pass the open resource down; do not let callees open their
  own.
- **Shape.**

  ```python
  with httpx.Client(timeout=10) as client, tempfile.TemporaryDirectory() as tmp:
      run(client, Path(tmp))
  ```
  ```ts
  await using conn = await pool.connect();      // TS 5.2+ explicit resource management
  // or: try { ... } finally { await conn.release(); }
  ```
- **Testing.** A test that forces an exception inside the block and asserts the
  resource was released (fake with a `closed` flag).
- **Replaces.** `open()` without `close()`; cleanup only on the happy path.
- **Source.** <https://peps.python.org/pep-0343/>

---

## Testing

<a id="test-doubles"></a>
### Test doubles taxonomy

- **Problem.** "Mock" is used for everything, so tests assert on calls when they
  should assert on outcomes, and break on every refactor.
- **Vocabulary.**

  | Double | Does | Use for |
  |---|---|---|
  | dummy | fills a parameter, never used | required arguments irrelevant to the test |
  | stub | returns canned answers | driving the code down a path |
  | spy | stub that records calls | asserting a side effect happened at the edge |
  | mock | pre-programmed expectations, fails on mismatch | protocols where the *call* is the outcome |
  | fake | a working lightweight implementation (in-memory store) | most service tests |
- **Rule.** Prefer fakes and stubs; assert on **returned values and resulting
  state**. Use spies/mocks only where the interaction *is* the behaviour (an
  email was sent, a write was not attempted in dry-run). Never mock what you do
  not own — wrap it in an [adapter](#adapter) and fake the adapter.
- **Testing consequence.** Fakes must pass the same [contract suite](#lsp) as the
  real implementation, or they drift.
- **Replaces.** `patch()` stacks of five decorators.
- **Source.** <https://martinfowler.com/bliki/TestDouble.html>
- **Further reading.** book `software-engineering` §12.2, through any `books` server.

<a id="test-names"></a>
### Test names state the rule

- **Problem.** `test_parse_ok` tells a later reader nothing about whether
  deleting it is safe, or which rule it guards.
- **Rule.** The name (or the docstring's first line) is a sentence stating the
  rule: `test_an_unset_scope_is_refused_not_treated_as_everything`. Where the
  rule came from an incident, the docstring says what the failure looked like.
  **Include the control**: if you assert that something is refused, assert that
  its neighbour is allowed, or a function that refuses everything passes.
- **Shape.**

  ```python
  def test_dry_run_is_the_default_and_writes_nothing(repo: FakeRepo) -> None:
      """Rule: a destructive command must be asked for. Control: --confirm writes."""
  ```
  ```ts
  it("treats an empty filter as everything, and an unset one as an error", () => { ... });
  ```
- **Replaces.** Numbered or happy-path-only test names.
- **Source.** <https://martinfowler.com/bliki/GivenWhenThen.html>
- **Further reading.** book `software-engineering` §21.3.1, through any `books` server.

<a id="mutation-proof"></a>
### Mutation proof

- **Problem.** A green test may not measure the behaviour at all — it passes
  with the fix removed.
- **Rule.** For every fix or rule-enforcing test, **break the code on purpose
  once** (revert the fix, flip the condition) and watch the test go red. Commit
  before mutating; restore from your own copy, never by letting version control
  decide what "restore" means.
- **Needed when.** Any test claimed as evidence for a fix or a rule.
- **Not when.** Trivial getters — but then the test is probably not needed.
- **Testing consequence.** The report names the mutation and the red result.
- **Replaces.** "N tests pass" as evidence.
- **Source.** <https://en.wikipedia.org/wiki/Mutation_testing>
- **Further reading.** book `software-engineering` §12.3.4, through any `books` server.
