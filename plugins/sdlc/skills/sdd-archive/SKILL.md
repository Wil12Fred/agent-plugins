---
name: sdd-archive
description: >
  Use when a change has landed and its spec must be closed: checks tasks and the evidence of each
  criterion, moves the behaviour that is now true into the living documentation, and then deletes,
  archives or marks the spec as the repository decided. Do not use while work remains
  (`sdd-implement`), to check the code (`sdd-analyze`), or to write a ticket's closing comment.
---

# Closing a change

A finished spec left beside the documentation ends up contradicting it. Closing means that **one
place** says how the system behaves now.

**Which change.** The folder named in the request; else the one whose ticket or name matches the
branch; else the only one not done under `specs/`. Two candidates: ask. Say which one is used.

## 1. Is it finished?

- Every task ticked; every criterion with its evidence, or "none" with its reason.
- The change is in the main branch: look in git, do not assume it.
- What the documents say is what the code does. In doubt, `sdd-analyze` first.

If something is missing, list it and ask. Closing anyway is the user's decision, and what was left out is
written down where step 2 says.

## 2. Move what is still true

Compare the spec's *Behaviour* with the living documentation: the package's README, `docs/`, or the
living specs if the repository has them (`specs/<domain>/`, `openspec/specs/`).

| In the spec | In the documentation |
|---|---|
| Added | written where a reader would look for it |
| Modified | **replaces** the old text; both are never left |
| Removed | deleted there too |
| Decisions, limits, what was not done | kept if somebody will need them |
| Tasks, discussion, progress | not moved: git has them |

Short goes to the README, long to `docs/<topic>.md` with a link. A contract others build against keeps
its own file. A rule the change taught is proposed for `sdd-constitution`, not slipped in here.

## 3. Close the folder

As the repository's rule says (`AGENTS.md` or the constitution):

- **delete** it: git keeps it;
- **archive** it: to `specs/archive/<YYYY-MM-DD>-<folder>/`, with `Status: done`. If the target exists,
  stop;
- **keep** it as a record: `Status: done`, with the date and a link to the documentation.

With no rule written, ask, recommending the first, and offer to write the choice in `AGENTS.md`.

Before deleting or moving, find who links to it: `git grep -n "specs/<folder>"`. Fix those links in the
same change. If other systems cite the path (a ticket, an audit), keep it in place.

**Show the text to be moved and what will happen to the folder, and act after a yes.** An uncommitted
spec is not deleted: git does not have it yet.

## 4. Report

What moved and to which file, what happened to the folder, links fixed and what stays pending.
Committing is the user's decision.

What comes from Spec Kit, what from OpenSpec and what is ours: [`references/origin.md`](references/origin.md).
