"""What this package says, in other languages: ``code`` of a :class:`opscore.said.Said` to a
``str.format`` template. English is where each sentence is made."""

from __future__ import annotations

from collections.abc import Mapping

ES: Mapping[str, str] = {
    "terminals.no_interrupt": (
        "stop no soportado para este terminal (usa tmux/Konsole/VS Code-bridge)"
    ),
    "terminals.interrupt_failed": "No pude interrumpir el pid {pid}: {why}",
    "terminals.vscode_tab": "VS Code (nueva pestaña)",
    "terminals.open_failed": "No pude abrir terminal ({target}): {why}",
    "terminals.cannot_open": (
        "No puedo abrir una terminal en {target}; hosts habilitados que pueden: {hosts}"
    ),
    "terminals.gone": "pid {pid} ya no existía",
    "terminals.no_permission": "sin permiso para terminar pid {pid}",
    "terminals.ended": "pid {pid} terminado (SIGTERM)",
    "terminals.ended_before_kill": "pid {pid} terminado",
    "terminals.killed": "pid {pid} forzado (SIGKILL)",
    "terminals.konsole_refused": (
        "Konsole rechazó sendText en {where}: {why}. Activa en Konsole → Configurar "
        "→ General → «Enable the security sensitive parts of the DBus API»."
    ),
    "terminals.not_submitted": "el texto quedó en el cuadro de entrada de {where} sin enviarse",
    "terminals.tmux_refused": "tmux rechazó las teclas para {target}: {why}",
}
