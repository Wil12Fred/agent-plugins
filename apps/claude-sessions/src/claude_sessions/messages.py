"""What this package says, in other languages: ``code`` of a :class:`opscore.said.Said` to a
``str.format`` template. English is where each sentence is made.

A template may also use ``{command}``: the program the reader restarts a worker with, which
only the caller who shows the sentence knows.
"""

from __future__ import annotations

from collections.abc import Mapping

from terminals import messages as terminals_messages

ES: Mapping[str, str] = {
    **terminals_messages.ES,
    # --- driving a session
    "claude.login": (
        "⚠️ La sesión necesita re-login (`/login`) — probablemente la PC se suspendió "
        "y se cayó la autenticación. Re-loguea y reintenta."
    ),
    "claude.limit": (
        "⚠️ Se alcanzó el límite de sesión de la cuenta. "
        "No es un fallo del script; reintenta cuando se restablezca."
    ),
    "claude.limit_until": (
        "⚠️ Se alcanzó el límite de sesión de la cuenta (se restablece {reset}). "
        "No es un fallo del script; reintenta cuando se restablezca."
    ),
    "claude.no_conversation": (
        "⚠️ No pude responder a esa sesión con `claude --resume`: o está **abierta/viva** "
        "(no se puede resumir mientras corre — hay que inyectar en su terminal), o se "
        "cerró/crasheó (p.ej. por suspensión). Reábrela, usa otra sesión, o `--fork`."
    ),
    "claude.no_new_answer": "(sin respuesta nueva — ¿la sesión recibió la instrucción?)",
    "claude.not_installed": "claude CLI no está en el PATH",
    "claude.timed_out": "claude excedió el tiempo ({limit}s)",
    "claude.no_output": "(sin salida)",
    "claude.not_found": "No se encontró la sesión: '{sid}'",
    "claude.ambiguous": (
        "El id '{sid}' corresponde a {count} sesiones de Claude; escribe más de él: {choices}"
    ),
    "claude.no_answer": "(no hay respuesta previa en esa sesión)",
    "claude.not_typed": "No pude inyectar en la sesión viva: {info}",
    "claude.not_busy": "`{short}` no está trabajando ahora",
    "claude.prompt_open": (
        "La sesión está preguntando algo en su terminal: lo que se escriba ahora respondería eso."
    ),
    "claude.not_created": "No pude crear la sesión: {why}",
    "claude.open_missing": "No se encontró el transcript de `{short}`.",
    "claude.open_live": "`{short}` ya está abierta.",
    # --- archiving
    "claude.archive_live": "No se puede archivar `{short}` porque sigue activa.",
    "claude.archive_no_transcript": "No se encontró el transcript de `{short}`.",
    "claude.archive_failed": "No pude archivar `{short}`: {why}",
    "claude.archived": "📦 Sesión `{short}` archivada (el transcript no se borró).",
    "claude.rename_shared": "`{short}` comparte nombre con {count} sesión(es) abierta(s) más, y "
    "/rename también las renombraría.",
    "claude.rename_typed": "✏️ Escribí `/rename {name}` en `{short}`, que está abierta.",
    "claude.renamed": "✏️ La sesión `{short}` ahora se llama «{name}».",
    "claude.form_gone": "Esa pregunta ya no está abierta.",
    "claude.form_unfit": "Las respuestas no encajan con las preguntas.",
    "claude.form_answered": "Respondido.",
    "claude.menu_chosen": "Elegido.",
    "claude.form_otherwise": (
        "Quedó respondido, pero no como elegiste: mira qué entendió la sesión."
    ),
    "claude.form_half": (
        "Se escribieron las respuestas, pero el formulario no terminó: complétalo en su terminal."
    ),
    "claude.permission_gone": "Ese permiso ya no se está pidiendo.",
    "claude.permission_unmeasured": (
        "Su terminal no muestra la pregunta como se midió: respóndela allí."
    ),
    "claude.permission_not_typed": "No se pudo responder en su terminal: {info}",
    "claude.permission_allowed": "Permitido, esta vez.",
    "claude.permission_denied": "Rechazado. Dile qué hacer en su lugar.",
    "claude.permission_stuck": ("La tecla entró, pero la pregunta sigue ahí: mira su terminal."),
    "claude.mode_bad": "Ese modo no se puede poner desde aquí.",
    "claude.mode_unread": ("No se puede leer su terminal para comprobar el modo: cámbialo allí."),
    "claude.mode_busy": "Está trabajando: espera a que termine para cambiarle el modo.",
    "claude.mode_not": "El modo no quedó como pediste; ahora es {mode}.",
    "claude.mode_is": "Modo de permisos: {mode}.",
    "claude.switch_closed": "`{short}` no está abierta",
    "claude.switch_busy": "Está trabajando: espera a que termine para cambiarle el modelo.",
    "claude.switch_bad": "Ese modelo o esfuerzo no existe en Claude Code.",
    "claude.switch_local": "A un modelo local, o desde uno, solo se cambia con la sesión cerrada.",
    "claude.switch_silent": "Se escribió `{command}` y la sesión no respondió: mira su terminal",
    "claude.rename_failed": "No pude renombrar `{short}`: {why}",
    "claude.unarchive_failed": "No pude desarchivar `{short}`: {why}",
    "claude.unarchived": "📤 Sesión `{short}` desarchivada: vuelve a aparecer en la lista.",
    "claude.delete_live": "No se puede eliminar `{short}` porque sigue activa.",
    "claude.delete_failed": "No pude eliminar `{short}`: {why}",
    "claude.deleted": "🗑️ Sesión `{short}` eliminada para siempre.",
    # --- what to do about a worker
    "claude.advice_backend": (
        "levantar Ollama/Qwen o cambiar este agente a `claude-code` antes de reintentar."
    ),
    "claude.advice_worker": (
        "revisar `tmux attach -t {session}` y el log del servicio del bridge; "
        "si no se recupera, `{command} worker restart`."
    ),
    "claude.advice_view": "abrir el worker en `tmux attach -t {session}` (Enter sobre él).",
    "claude.advice_dialog": "responder el diálogo abierto en `tmux attach -t {session}`.",
}
