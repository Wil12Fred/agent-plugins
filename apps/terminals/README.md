# terminals

Type into, interrupt or open the terminal that hosts a process: tmux, Konsole or VS Code. It
knows nothing about what runs inside, and needs nothing else from this repository but
`opscore`.

## Command

```bash
terminals hosts                      # kinds of terminal: enabled, order, usable here
terminals locate <pid>               # which one runs that process
terminals send <pid> "text"          # type it and press Enter
terminals interrupt <pid>            # press ESC
terminals open "command" --cwd DIR   # in a new visible terminal (--in, --name)
terminals config show | example
```

`--json`, `--quiet` and `--hosts` go before the subcommand. `send`, `interrupt` and `open`
refuse without `--confirm-prod-write`; `--dry-run` says what they would do.

## Library

```python
import terminals

terminals.locate(pid)  # (host, target) or None
terminals.send(pid, "hello", unsent=check)  # (ok, where or why not)
terminals.send(pid, "one\ntwo", newline="\x1b\r")  # the lines kept, with that key between them
terminals.interrupt(pid)
terminals.press(pid, keys)  # no Enter after them; tmux and Konsole
terminals.screen(pid)  # what it shows, or None: VS Code gives no way
terminals.open_terminal("command", cwd, name="tab")
```

A caller that can recognise its own program's input box passes `unsent(screen, message)`, and
a swallowed Enter is pressed again (Konsole only: the others do not read the screen back).

A message is typed as `terminals.pieces(message, newline)` says. Without `newline` it is one
line, since a line break typed would submit what came before it; with the key that starts a new
line in its program's input box, its lines, indents and blank lines stay. Control characters are
left out (an ESC would be a key), and no piece is longer than `PIECE` (400) characters: typed in
one burst, a TUI can take a long message as a paste. A host with `send_pieces(target, pieces,
unsent)` types them one by one; one with only `send` is given them joined. The VS Code
[extension](../../tools/vscode-terminal-bridge) types them one by one from version 0.0.2; an
older one types the whole text at once.

## Configuration

Option → environment → `$XDG_CONFIG_HOME/terminals/config.toml` (or the file in
`TERMINALS_CONFIG`) → default. Every variable is `TERMINALS_` + the key in capitals.

| Key | Default | |
|---|---|---|
| `hosts` | `tmux, konsole, vscode` | which to try, in order; an unknown name is an error |
| `open_in` | `auto` | where `open` opens: VS Code when running, else a window |
| `settle_base`, `settle_max` | `0.8`, `3.0` | seconds between typing and Enter |
| `retries`, `recheck` | `4`, `1.5` | checks that the text was taken, and seconds between them |
| `tmux_timeout` | `10` | seconds a tmux command may take |
| `pane_width`, `pane_height` | `200`, `50` | size of a detached tmux session |
| `qdbus`, `konsole` | found, `konsole` | the programs |
| `vscode_process`, `vscode_names` | `/usr/share/code/code`, `code` | how a running VS Code, and a process inside one, are recognised |
| `vscode_inbox` | `~/.claude/vscode-inbox.jsonl` | the file the [extension](../../tools/vscode-terminal-bridge) reads |

Settings are read when used. `terminals.config.use(provider)` replaces where they come from.

The published extension reads the default inbox path and nothing else: change `vscode_inbox`
only together with it. `CLAUDE_HOME` still moves the file when the key is unset (deprecated).

## Another kind of terminal

A package that exposes an object with `name`, `find`, `describe`, `send` and `interrupt` (and
optionally `available`, `open`, `press`, `screen`) under the entry point group `terminals.hosts` adds a host; it
is used once its entry point name is listed in `hosts`. See `terminals.hosts.Host`.

## Konsole

Needs *Configure Konsole → General → Enable the security sensitive parts of the DBus API*.
With it on, any program in your session can type into your terminals.
