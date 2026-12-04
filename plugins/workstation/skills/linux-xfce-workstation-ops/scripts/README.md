# scripts/

Standalone helpers that back this skill's procedures, kept as real files so they
can be run, linked and tested (`plugins/workstation/tests`, run by `make scripts`).
They travel with the skill on both install paths: a Claude Code plugin is
installed by copying its directory, and `make install-agents` links each skill
directory into `~/.agents/skills/`.

Install one onto your `PATH` by linking it, so the repository stays the single copy:

```bash
ln -sfn "$PWD/<script>" ~/.local/bin/<name>
```

## Index

| Script | Does | Doc |
|---|---|---|
| [`webapp_launch.py`](webapp_launch.py) | Open a web page as its own desktop application: menu entry, icon in the task list and window switcher, own profile and user agent. | [`webapp_launch.md`](webapp_launch.md) |

## Conventions

- **English only, no proper nouns**, as in the rest of the repository.
- **Each script carries its own doc** as a sibling `<script>.md`.
- **Stdlib only.** A skill is installed by copying a directory; it cannot bring a
  virtual environment along.
