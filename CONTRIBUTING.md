# Contributing

Thanks for looking. This repository takes outside contributions, and holds them
to the same bar as its own work. That bar is short, but every part of it is
enforced, by the pre-push hook or by review.

## Set up

You need [`uv`](https://docs.astral.sh/uv/), Python 3.11+, `git`, and the
Claude Code CLI (`npm install -g @anthropic-ai/claude-code`). `make validate` uses
the CLI to check the plugin manifests. It needs no account.

```bash
git clone https://github.com/Wil12Fred/agent-plugins.git
cd agent-plugins
make sync       # install every package
make check      # lint + typecheck + tests + plugin manifests + namegate
make hooks      # once: every push runs the gates first
```

`make check` is the bar. There is no CI: the `pre-push` hook (`make hooks`) runs `make check`
and `make ui-check` on exactly the commits being pushed, in a checkout of their own, so work you
have not committed neither helps nor hurts. If it is green in your tree and red in the hook,
something is not committed. Do not retry until it passes.

How the repository is laid out, how to add a package, and how to write a test
here: [`AGENTS.md`](AGENTS.md).

## The one rule: no names

**Nothing here may name a company, a product, a customer, a hostname, a ticket
key or a person's account.** Not in code, a docstring, a test fixture, a default
value, a file path or a commit message.

Two consequences that are easy to miss:

- **A default is a name.** `DEFAULT_CLUSTER = "prod-cluster-7"` is somebody's
  cluster.
- **A fixture is a name.** `api.acme.com` in an assertion is the same leak as in
  source, and it is the one that survives review. Use `example.com` / `.test`
  domains (RFC 2606) and invented words.

### How the gate checks it

`tools/namegate.py` (`make namegate`) reads every tracked file and every
tracked path. It hashes each word, each camelCase or letter-digit part of a word,
and every run of up to three consecutive words on a line, using SHA-256 over the
normalised lowercase text. It fails if any digest is in
`tools/namegate.denylist`. Findings are reported as `file:line` and an entry
number, **never the matched text**, because a public CI log counts as publishing.

The denylist holds digests, not names, so the repository does not publish what
it is protecting. **This hides the names from a casual reader, not from someone
determined.** Anyone who already guesses a name can hash it and confirm it. The
gate is built to stop accidental leaks, not to keep a secret from an adversary.

It also checks a short list of **secret shapes**: private key blocks, chat
platform tokens, cloud access key ids, code-host tokens, and long hex or UUID
values assigned to something called a key, secret, token or password. When a test
fixture really has to look like a secret, put `namegate: allow` on that line. The
pragma exempts **only the secret layer**. A name has no use in a fixture that a
pragma could excuse.

If the gate flags your PR, remove the name. Do not reword it to get past the
tokenizer: a reviewer will read it the same way the gate did.

### Adding a term (maintainers)

```bash
python3 tools/namegate.py --add        # prompts for the term, does not echo it
git add tools/namegate.denylist
```

- Pass the term on stdin, not as an argument, because an argument ends up in
  your shell history.
- A term may be at most three words. A longer one would never match, so `--add`
  refuses it.
- Never write the plaintext in the commit message, the PR or a review comment.
  Say "adds one denylist entry".
- Run `make namegate` straight after. The new entry may already occur somewhere
  in the tree.

`tools/namegate.exceptions` excuses **one entry in one file**, with a reason (for
example, a licence copyright line has to name its holder). An exception that no
longer matches anything fails the gate as stale. Only a maintainer adds one.

## Refuse rather than guess

A wrong default does not raise an error. It produces **an answer**, and readers
trust answers. So there is no default host, cluster, project or filter. A missing
value raises `ConfigError` **naming the variable that fixes it**. Where "no scope
at all" is genuinely wanted, keep three states: `None` (unset, refuses), `""`
(deliberately everything), a value. The full reasoning is in
[`AGENTS.md`](AGENTS.md).

## Tests must be shown to fail

A test that has never failed has not been tested itself. For every test you add:

- the docstring **names the rule it enforces**, and the suite includes a
  **control**, a case asserting the opposite direction;
- you have **broken the code under test on purpose and watched the test go
  red**, then restored it. Commit before you mutate, and restore from your own
  copy, not with `git checkout --`.

Say in the PR description what you mutated and what failed. "All tests pass"
is a count, not evidence.

Integration tests that need a real account or network are opt-in
(`make integration`) and **skip with a reason** when unconfigured.

## One feature per pull request

A PR does one thing. A fix found on the way goes in its own commit, and if it is
unrelated, in its own PR. Two changes in one diff make a review nobody can carry
out properly.

Commits follow the style already in the history:

```
type(scope): subject in the imperative, lowercase

Why, not what. Wrapped at ~72 columns.
```

`type` is one of `feat`, `fix`, `test`, `docs`, `chore`, `ci`, `refactor`.
`scope` is the package or area (`slack-bridge`, `agent-toolkit`, `namegate`, …)
and may be left out for repository-wide changes. Write everything in English:
code, comments and commit messages.

If you change what a package contains, change the counts its README states. No
gate checks them.

## Integrations: public behaviour only

Several packages talk to third-party services. When you document or implement
one:

- describe **only publicly documented vendor behaviour**, or behaviour you
  observed yourself and can describe without anyone's private data;
- **never copy vendor documentation obtained under partner, NDA or customer
  terms**, and never paste large parts of public docs either. Link to them;
- **never include credentials, tokens, account ids, real hostnames or personal
  data**, not even "expired" ones and not even in a fixture.

## Review

A pull request merges when:

1. **The gates are green.** The maintainer runs them on the branch: there is no CI.
2. **One maintainer has approved it.** The maintainer is the code owner
   (`.github/CODEOWNERS`), and their review is required.

The PR template carries the checklist. Fill it in rather than deleting it.

## Security

Do **not** open a public issue for a vulnerability or a leaked secret. See
[`SECURITY.md`](SECURITY.md).

## Licence

By contributing you agree that your contribution is licensed under the
repository's [MIT licence](LICENSE).

## Releasing a plugin change

Bump the plugin version — in its `.claude-plugin/plugin.json` **and** its
`.codex-plugin/plugin.json`, never in the root `.claude-plugin/marketplace.json` (plugin.json wins
over it, so a second copy only drifts; `make validate` refuses one) — in any PR that changes what
the plugin ships.
Claude Code re-copies an installed plugin only when its version changes;
`claude plugin update` on an unchanged version reports "already at the latest
version" and keeps the old files (measured: a merged hook and skill stayed
invisible until the bump).
