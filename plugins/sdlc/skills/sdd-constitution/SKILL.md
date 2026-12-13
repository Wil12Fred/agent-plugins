---
name: sdd-constitution
description: >
  Use to write or amend the rules every change in a repository must respect (its constitution),
  or to start working spec-first there: gathers the rules already stated, gives them one
  home, and leaves in AGENTS.md the few lines that make every session follow them. Do not use
  for the rules of one change (`sdd-specify`) or to write code.
---

# The constitution

The rules every change respects. A spec ends with its change; the constitution outlives it.

## 1. Look

- Rules already written: `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `.specify/memory/constitution.md`,
  ADRs, what CI refuses. Note any rule stated in two places.
- The home of specs (`specs/`, `docs/specs/`, `openspec/`), and whether branches carry ticket keys.
- `.specify/` with its scripts, or `openspec/`: the repository chose a tool. Keep its layout and
  its own commands; only fill what is missing.

## 2. Propose

1. **Home.** Few rules: a section of `AGENTS.md`. Many, or Spec Kit's layout:
   `.specify/memory/constitution.md` from the template below, with `AGENTS.md` saying when to open it. One home only, versioned either way: a leading dot
   hides a folder from a listing, not from git.
2. **Rules.** Each one: what must hold, why, its exceptions, and what checks it (a command, or a
   person). Testable wording: MUST, not "should try to". Take them from what the repository or
   the user says. **Never invent one**: it is later enforced as if somebody had decided it.
   - What nobody has said is written *not stated*, exceptions above all: "none" is a decision too.
   - Your suggestions go in the reply, not in the file. Each is adopted only if the user picks it by
     name; "go ahead" accepts the home, the block and the rules that already existed.
3. **Finished specs.** `sdd-archive` needs the repository's choice: delete after moving what is
   useful (recommended; git keeps it), move to `specs/archive/`, or keep in place as a dated record.

A rule about *how to operate* the repository (start it, deploy it) is not a principle: it stays in
`AGENTS.md`.

## 3. Show, then write

Show the exact text and the files, and write once the user agrees:

- the rules, in their home. Amending: say what changes, which open specs it affects, and raise
  the version when the file carries one (major: a rule removed or redefined; minor: added;
  patch: wording);
- the block for `AGENTS.md` below, filled in and otherwise as it is. Merge it with a section that already covers this; never leave two.

A feature asked for in the same message is not done here: name it, and point at `sdd-specify`.

## 4. Check

Every path named exists; no rule is in two files; `git check-ignore -v <file>` prints nothing (an
unanchored `memory/` in `.gitignore` hides `.specify/memory/`). Committing is the user's decision.

## Template: the constitution in its own file

````markdown
# Constitution

Version: 1.0.0. Amended: <YYYY-MM-DD>

Every spec lists the rules below that it touches. An exception is justified in the spec, before any code.

## <Name of the rule>

- **Rule:** <what MUST hold>
- **Why:** <the failure it prevents>
- **Exceptions:** <which, none, or not stated>
- **Checked by:** <command, or who>

## Changing this file

In its own change, never inside a feature. <Who approves it.>
````

## Template: the block for `AGENTS.md`

````markdown
## Specs

- A change bigger than a small fix starts with `specs/<folder>/spec.md`, and is approved before any
  code. A bug needs only its reproduction, its criterion and its regression test.
- The spec names the rules of <this file | the constitution> it touches and justifies any exception.
- Acceptance criteria come from whoever asked; proposed ones are marked (proposed).
- Each criterion ends with its test and its evidence. "None" is allowed; a blank is not.
- When the work lands, what is still useful moves to the README or `docs/`, and the spec <is deleted |
  moves to `specs/archive/` | stays as a dated record>.
````

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
