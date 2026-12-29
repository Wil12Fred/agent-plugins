"""What this package says, in other languages: ``code`` of a :class:`opscore.said.Said` to a
``str.format`` template. English is where each sentence is made."""

from __future__ import annotations

from collections.abc import Mapping

from terminals import messages as terminals_messages

ES: Mapping[str, str] = {
    **terminals_messages.ES,
    "codex.login": ("Codex necesita autenticación. Ejecuta `codex login` localmente y reintenta."),
    "codex.no_resume": "No se pudo encontrar/resumir la sesión Codex indicada.",
    "codex.advice_worker": (
        "revisa `tmux attach -t {session}` y el log del servicio; si no se recupera, "
        "reinícialo con `worker restart` del gestor de sesiones"
    ),
    "codex.advice_view": "revisa `tmux attach -t {session}` y responde lo que Codex está mostrando",
    "codex.advice_stuck": (
        "revisa `tmux attach -t {session}`; si nada avanza, reinícialo con `worker restart` del "
        "gestor de sesiones (`--fresh` para un hilo nuevo)"
    ),
    "codex.no_final": "(la sesión terminó sin mensaje final)",
    "codex.still_working": (
        "⏳ Codex sigue trabajando (más de {minutes} min). Responde solo "
        "`{short}` en este thread para ver su última respuesta cuando termine."
    ),
    "codex.still_working_progress": (
        "⏳ Codex sigue trabajando (más de {minutes} min). Último avance ({when}):\n{note}\n\n"
        "Responde solo `{short}` en este thread para ver cómo va."
    ),
    "codex.progress": "⏳ Codex sigue trabajando. Último avance ({when}):\n{note}",
    "codex.no_answer": "(no hay respuesta previa en esa sesión)",
    "codex.not_typed": "No pude inyectar en la sesión Codex viva: {info}",
    "codex.busy": "Codex está ocupado en otro proceso; espera a que termine.",
    "codex.switch_busy": (
        "Codex está ocupado; espera a que termine su turno para cambiar el modelo."
    ),
    "codex.switch_closed": "La sesión Codex no está abierta en un terminal.",
    "codex.switch_bad": "Ese modelo o esfuerzo no está disponible en esta instalación de Codex.",
    "codex.permission_gone": "Ese permiso ya no se está pidiendo.",
    "codex.permission_not_typed": "No se pudo responder en su terminal: {info}",
    "codex.permission_allowed": "Permitido, esta vez.",
    "codex.permission_denied": "Rechazado.",
    "codex.archived": "📦 Sesión `{short}` archivada (el transcript no se borró).",
    "codex.renamed": "✏️ La sesión `{short}` ahora se llama «{name}».",
    "codex.not_renamed": "Codex no renombró `{short}`: {why}",
    "codex.not_archived": "Codex no archivó `{short}`: {why}",
    "codex.not_unarchived": "Codex no desarchivó `{short}`: {why}",
    "codex.unarchived": "📤 Sesión `{short}` desarchivada: vuelve a aparecer en la lista.",
    "codex.not_deleted": "Codex no eliminó `{short}`: {why}",
    "codex.delete_nothing": "No quedaba nada de `{short}`.",
    "codex.deleted": "🗑️ Sesión `{short}` eliminada para siempre.",
    "codex.delete_open": "No se puede eliminar `{short}`: sigue abierta.",
    "codex.archive_open": "No se puede archivar `{short}` porque sigue activa.",
    "codex.ambiguous": (
        "El id '{sid}' corresponde a {count} sesiones de Codex; escribe más de él: {choices}"
    ),
}
