# scripts/

Standalone helpers that back this skill's procedures, kept as real files so they
can be run, linked and tested. They travel with the skill on both install paths
(plugin copy and `make install-agents`).

Install one onto your `PATH` by symlinking it, so the running tool and the
repository are one file:

```bash
ln -sfn "$PWD/<script>" ~/.local/bin/<name>
```

## Index

| File | Does | Doc |
|---|---|---|
| [`sink_keepawake.py`](sink_keepawake.py) | User service: while sound plays through one chosen output, keep the screen on. Meant not to block locking (not yet measured). | [`sink_keepawake.md`](sink_keepawake.md) |
| [`sink-keepawake.service`](sink-keepawake.service) | The systemd `--user` unit that runs it with the graphical session. | same |
