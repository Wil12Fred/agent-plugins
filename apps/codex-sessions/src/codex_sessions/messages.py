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
    "codex.archived": "📦 Sesión `{short}` archivada (el transcript no se borró).",
    "codex.not_in_index": "No encontré la sesión Codex `{short}` para archivarla.",
    "codex.archive_open": "No se puede archivar `{short}` porque sigue activa.",
    "codex.ambiguous": (
        "El id '{sid}' corresponde a {count} sesiones de Codex; escribe más de él: {choices}"
    ),
}
