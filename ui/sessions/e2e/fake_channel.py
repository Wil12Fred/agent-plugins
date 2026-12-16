"""A scripted agent channel for the browser e2e: the `chat` profile's routes.

What the message says picks the answer: "fail" ends in an error event, "slow" streams
partials for a few seconds, anything else is answered at once. Every call is kept, and
`GET /_calls` returns them, so a spec can check what the app sent. What was said is kept where
the scripted session manager reads it (``FAKE_CHATS``), as the programs do with theirs.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALLS: list[dict[str, object]] = []
CHATS: dict[str, dict[str, object]] = {}
"""By the id of their session: ``{key, model, at, messages}``."""
MODELS = {
    "models": [
        {"id": "gateway-chat:local", "label": "Local", "engine": "gateway-chat", "available": True,
         "reason": None, "context_window": 65536},
        {"id": "claude:off", "label": "Signed out", "engine": "claude", "available": False,
         "reason": "not signed in", "context_window": None},
        {"id": "codex:fast", "label": "Fast", "engine": "codex", "available": True, "reason": None,
         "context_window": 258400},
    ],
    "default": "codex:fast",
}


def keep() -> None:
    with open(os.environ["FAKE_CHATS"], "w", encoding="utf-8") as file:
        json.dump(CHATS, file)


class Channel(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def _json(self, status: int, payload: object) -> None:
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _frame(self, event: str, data: object) -> None:
        self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
        self.wfile.flush()

    def do_GET(self) -> None:
        if self.path == "/_calls":
            return self._json(200, CALLS)
        CALLS.append({"method": "GET", "path": self.path})
        if self.path.endswith("/models"):
            return self._json(200, MODELS)
        # A chat of an engine with no sessions has an id with a prefix and no dashes.
        ids = {sid: f"conv_{sid.replace('-', '')}" for sid in CHATS}
        return self._json(200, {"sessions": [
            {"key": chat["key"], "model": chat["model"], "session_id": ids[sid]}
            for sid, chat in CHATS.items()]})

    def do_DELETE(self) -> None:
        CALLS.append({"method": "DELETE", "path": self.path})
        for sid in [s for s, chat in CHATS.items() if chat["key"] == self.path.split("/")[-1]]:
            del CHATS[sid]
        keep()
        self._json(200, {"state": "none", "forgotten": True})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        CALLS.append({"method": "POST", "path": self.path, "body": body})
        key = self.path.split("/")[-2]
        text = str(body.get("text", ""))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        sid = str(uuid.uuid5(uuid.NAMESPACE_URL, key))
        self._frame("start", {"session_id": f"conv_{sid.replace('-', '')}", "resumed": False, "key": key, "profile": "chat"})
        if "fail" in text:
            return self._frame("error", {"code": "engine_failed", "message": "The model failed.",
                                         "retryable": True})
        if "slow" in text:
            self._frame("status", {"stage": "generating", "elapsed_ms": 0, "detail": ""})
            for upto in ("Thinking", "Thinking about", "Thinking about it"):
                time.sleep(1.0)
                self._frame("json.delta", {"partial": {"reply": upto}})
            time.sleep(1.0)
            self.wfile.write(b": ping\n\n")
            self.wfile.flush()
            time.sleep(1.0)
        turns = len(body.get("history") or []) // 2
        reply = f"echo: {text} (after {turns} exchanges, on {body.get('model')})"
        chat = CHATS.setdefault(sid, {"key": key, "model": body.get("model"), "messages": []})
        chat["at"] = time.time()
        chat["messages"] += [{"role": "user", "content": text},  # type: ignore[operator]
                             {"role": "assistant", "content": json.dumps({"reply": reply})}]
        keep()
        self._frame("usage", {"context_tokens": 12_400, "context_window": 65_536})
        self._frame("done", {"output": {"reply": reply}, "text": json.dumps({"reply": reply}),
                             "stop_reason": "end"})

    def log_message(self, format: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Channel)
    server.daemon_threads = True
    server.serve_forever()
