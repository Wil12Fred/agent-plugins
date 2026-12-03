# claude-sessions

Find, drive and supervise Claude Code sessions.

| Module | Does |
|---|---|
| `sessions` | list, resolve, resume, type into, archive; `agents()` includes jobs the CLI omits |
| `backend` | which model/provider a worker runs on (`AGENT_BACKEND`, `AGENT_MODEL`) |
| `worker`, `tmuxworker`, `restart` | keep a named worker alive in its permission mode |
| `remotecontrol` | is a named session reachable from claude.ai |
| `spec` | `WorkerSpec`: what a supervisor must declare |
| `engine` | the plugin, under the `slackbridge.engines` entry point |

Depends on `terminals` and `opscore`; knows no conversation service.
