# terminals

Type into, interrupt or open the terminal that hosts a process: tmux, Konsole or VS Code.

```python
import terminals

terminals.send(pid, "hola", unsent=check)   # (ok, where or why not)
terminals.interrupt(pid)
terminals.open_terminal("command", cwd, name="tab")
```

- It knows nothing about what runs inside. A caller that can recognise its own program's
  input box passes `unsent(screen, message)`, and a swallowed Enter is pressed again
  (Konsole only: tmux and VS Code do not read the screen back).
- A host is any object with `find`, `describe`, `send` and `interrupt`; `HOSTS` is the order
  they are tried in.
- Konsole needs *Configure Konsole → General → Enable the security sensitive parts of the
  DBus API*. With it on, any program in your session can type into your terminals.
