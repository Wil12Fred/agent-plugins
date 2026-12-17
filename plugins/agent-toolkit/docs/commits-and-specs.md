# Commits and specs

How to answer, months later, *which work was this commit part of, and was that work finished when
it reached the main branch?* `agentctl commits` checks it, in any repository that declares the
rule. Where there is no `[commits]` table, nothing is checked.

## The rule

1. **A commit names the spec it worked on**, in a `Spec:` line at the end of its message.
2. **A commit that changes a spec's state says so**, in a `Spec-State:` line.
3. Optional: **work reaches a protected branch when its spec is done.** A repository chooses
   whether that holds for everything, only for some paths, or not at all.

```
feat(search): results keep the order they were asked in

Why, when the diff does not say it.

Spec: search
Spec-State: search in progress -> implemented
Co-Authored-By: Somebody <somebody@example.invalid>
```

- A commit that serves two specs repeats the line.
- `Spec: none (<reason>)` is for work that belongs to no spec, such as a typo. `git log
  --grep='^Spec: none'` lists them, so the excuse stays visible.
- A spec with no file before is `new`; one whose file is deleted is `removed`.
- A commit that only copies states from a tracker names the changes and no spec:
  `Spec: none (copied from the tracker)`, plus its `Spec-State:` lines.

## Why lines at the end of the message

They are git trailers: git reads them itself (`git log --format='%(trailers:key=Spec)'`), and they
survive a rebase, a cherry-pick and a merge, since they are part of the message. A branch name
goes away with the branch, a subject has no room for two specs, and a note (`git notes`) is not
pushed by default.

**What breaks them.** git reads only the last paragraph, and only if it holds nothing else. A blank
line between `Spec:` and `Co-Authored-By:`, or a `Refs #12` among them, and git ignores the line
although a person still sees it. The check says this apart from "the line is missing".

No ISO, IEEE or similar standard we read asks for this in each commit. They ask that work can be
traced to what required it; this is one cheap way to have that.

## Choosing when work may enter

| Choice | Fits |
|---|---|
| no `[commits.done]` | a repository that only wants to know what each commit was for |
| `[commits.done]` with `exempt` | **the suggested one**: code waits for its spec, while a change to the specs alone enters in any state, so a plan is never stuck on a branch |
| `[commits.done]` left empty | a repository where nothing at all enters half done |

A spec that takes weeks would hold its branch for weeks. Give its steps an id and a state of their
own (below), and each finished step enters by itself.

## Declaring it

In `.agent-rules.toml`:

```toml
[commits]
protected = ["main"]                # required: no branch is assumed
# types = ["feat", "fix", ...]      # the Conventional Commits ones by default; [] leaves subjects alone
# trailer = "Spec"
# state_trailer = "Spec-State"

[commits.done]                      # leave the table out and no state blocks anything
exempt = ["specs/**"]               # or `applies_to = ["src/**"]`; an exemption wins

[[commits.spec]]                    # one for each kind of spec
name = "feature"
id = '[a-z][a-z0-9-]+'              # a regular expression
file = "specs/{id}/README.md"       # `*` matches inside one folder
state = '^Status: (?P<state>\w[\w ]*\w)'
done = ["implemented"]              # compared without case

[[commits.spec]]                    # the steps of a plan: a row each, in the plan's own file
name = "step"
id = '(?P<plan>P\d+)\.\d+'
file = "plans/{plan}-*.md"          # a named group of `id`
state = '^\| {id} \| (?P<state>[^|]+?) \|'
done = ["Done"]
```

- `state` is searched line by line and the first match counts. It may have a second group,
  `category`; `done` is compared with both. That is for trackers with many state names and few
  categories.
- `ignore_case = true`: the id `P1` is the file `p1-move.md`.
- `removed_is_done = true`: for a repository that deletes a spec when its work lands.
- An unknown key, a missing `done` or one id in two files is an error, never a check turned off.

**Then look at what it finds**, before trusting it. A pattern that matches nothing shows here as
a kind with 0:

```bash
agentctl commits specs
```

## Turning it on

```bash
agentctl commits install            # writes commit-msg and pre-push where there is none
agentctl commits range origin/main..HEAD
```

A hook that already exists is somebody's gate and is **never replaced**: the command prints the
lines to add to it, and exits 7. The hooks call `agentctl`; set `AGENTCTL` to run it another
way. If it cannot run, the commit or the push is refused, not let through.

Only what is pushed from then on is judged, so an old history needs no rewriting.

## What checks what

| Check | When | Sees |
|---|---|---|
| `commits message` | the `commit-msg` hook | one message against what is staged |
| `commits pre-push` | the `pre-push` hook, for a protected branch | every commit about to enter, exactly |
| `commits range BASE..TIP` | by hand, or in CI | the same as `pre-push`, on any range |

What each one misses:

- **`commit-msg` does not run** for a fast-forward, nor for most commits a rebase, a cherry-pick or
  a revert makes. `pre-push` sees those.
- **`--no-verify` skips either hook.** A later `range` still finds the commit.
- **A server's merge button runs no local hook.** Run `range` on the branch before merging, or put
  it in CI. Nothing here can stop that merge by itself.
- **`--amend` looks like a new commit to the hook**, so it accepts the state lines that fit either
  reading. `pre-push` and `range` are exact, and also refuse a state change that did not happen.
- A merge commit, and a message git starts with `fixup!`, `squash!` or `amend!`, pass the hook. The
  last three are refused at the protected branch.
- The first push of a protected branch checks only its last commit, and says so.
- A spec's state is what its file says. Whether the work is really finished is for a person.

## Reading the history

```bash
git log --grep='^Spec: search$'                 # everything done for one spec
git log --grep='^Spec-State: .* -> implemented$'  # when each one was finished
```
