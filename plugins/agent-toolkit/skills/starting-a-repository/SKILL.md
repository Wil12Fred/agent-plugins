---
name: starting-a-repository
description: >
  Use when creating a repository, or writing the first notes, README or docs of one that has
  no AGENTS.md: ask who will read it, decide its language from that audience and not from the
  language of the chat, write a short AGENTS.md, a CLAUDE.md that imports it and an
  .agent-rules.toml with the language rule and its exceptions, then run the check once. Do
  not use to audit a repository that already has its rules (`agentctl detect`,
  `agentctl rules --check`, `@agent-repo-auditor`).
---

# Starting a repository

A repository's rules live inside it, so a new one starts with none: whatever the agent writes
first sets the pattern every later file copies. The failure this skill exists for was measured:
a public repository got English code and commits, and a 470-line main notes file in the
language the owner was chatting in, because nothing in the repository said otherwise.

## 1. Ask who reads it, before writing anything

- **Who is the audience?** Public, a team, a supervisor, only the owner.
- **Which language do they read?** The audience decides, never the chat. Default for anything
  in a repository: English. A deliberate exception (a course written for Spanish readers, a
  thesis a committee reads in its language) is the owner's decision, stated in the rules.
- **What may it never contain?** Names of employers, clients, hosts, accounts; data that is
  not the owner's to publish. Ask before the first commit of a public repository, not after.

If the owner is not there to answer, write English and say in your reply that you assumed it.

## 2. Write the three files

Keep them short: they are read in every session.

`AGENTS.md`, the rules and nothing else:

```markdown
# AGENTS — how to work in this repository

**Language.** Every file is written in English — prose, comments, commit messages, file
names — whatever language the conversation is in. <exceptions, if the owner made any>

**What this repository is.** <one or two sentences: purpose and audience>

**Checks.** `<the command that must pass before a commit>`
```

`CLAUDE.md`, so Claude Code loads the same rules (Codex and others read `AGENTS.md` itself):

```markdown
@AGENTS.md
```

`.agent-rules.toml`, the part a tool measures:

```toml
[[rule]]
name = "english-everywhere"
kind = "language"
expect = "english"
rule = "Every file is written in English, whatever language the conversation is in."
why = "The audience reads English; the chat language is not the audience."
```

**Write the exceptions.** A rule without its carve-outs is a stricter rule: quoted text, data,
test fixtures in another language. Only the owner decides one; add each as an `exempt` glob,
for example `exempt = ["tests/fixtures/es/**"]`. A rule that has none says so by omitting the
key, as above.

## 3. Run the check once

```bash
agentctl rules --check .    # exits 7 on a violation; reports how many files it weighed
```

Read the count: a pass over zero files is not a pass. A file is weighed only from 40 words on,
so on a new repository expect one file, `AGENTS.md`, or none when its purpose is a single short
line (`CLAUDE.md` and the TOML are always shorter). Zero has two causes: no governed file reached
40 words (count `AGENTS.md`'s first), or the rule's `applies_to` and `exempt` matched nothing.
Either way the rule is not measured yet: say so in your reply, and run the check again once the
first real prose exists (a README, notes).

What the check cannot see, and you must read yourself:

- **Commit messages, file names and identifiers.** It weighs prose (markdown and text) and the
  comments and docstrings of the source files it knows, nothing else.
- **Files under 40 words.**
- **Any language but English and Spanish.** It tells only those two apart. For a chat in any
  other language, read the files, and say in your reply that the rule was read, not measured.

To make the rule a gate rather than a report, put the command in the repository's own check
(`make check`, a pre-commit or pre-push hook); otherwise it is read, not enforced, and say which
in your reply.

## Not this skill

- Repository already set up: audit it with `agentctl detect .` and `agentctl rules --check .`,
  or `@agent-repo-auditor`.
- The owner's global defaults (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`) are the owner's
  settings: propose a change, never make it.
