#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["faster-whisper", "av<17"]
# ///
"""Print what is said in a recording, heard on this machine: what
``SESSIONS_API_TRANSCRIBE_COMMAND`` runs. Nothing leaves the computer; the model
(``SESSIONS_TRANSCRIBE_MODEL``, default ``small``) is downloaded once, the first time."""

import os
import sys

from faster_whisper import WhisperModel

model = WhisperModel(
    os.environ.get("SESSIONS_TRANSCRIBE_MODEL") or "small", device="cpu", compute_type="int8"
)
heard, _ = model.transcribe(sys.argv[1], vad_filter=True)
print(" ".join(part.text.strip() for part in heard))
