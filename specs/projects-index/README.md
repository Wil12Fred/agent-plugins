# Workers of several projects on one machine

Status: **implemented** (2026-12-13), in `apps/agent-sessions` (`agent_sessions.projects`).

## Why

One machine runs the workers of several projects, but the session manager read one routes
file. Two projects therefore shared it as a copy of both, and a copy drifts from the
repositories it came from.

## Decision

A project's workers live in its own repository. A file of the user's,
`$XDG_CONFIG_HOME/agent-sessions/projects.toml` (or `AGENT_SESSIONS_PROJECTS_FILE`), only
lists the checkouts; their routes files are read in place and nothing is copied. Keys and
examples: the package README, *Workers of several projects*.

- **Order:** a `routes_file` set by name, alone; else the projects file; else the default
  `routes.toml`. With no projects file nothing changes.
- **One owner:** a profile, a route name or a channel declared by two projects is refused.
- **A broken project stops the load**, naming it. A project skipped in silence reads exactly
  like a project with no alerts. The cost: one project's mistake keeps every project's
  listener from starting, so run `routes check` before a restart.

## Known limit

`agents_dir` is the whole machine's: two projects that each set their own are refused. A
profile can name its agent by absolute folder (`agent = "{project}/agents/<name>"`) instead.
