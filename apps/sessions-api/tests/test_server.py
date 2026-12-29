"""sessions-api against a fake agent channel on loopback."""

from __future__ import annotations

import dataclasses
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from sessions_api import server  # noqa: E402

FAKE = Path(__file__).resolve().parent / "fake_agent_sessions.py"
CHANNEL_KEY = "channel-key"
TOKEN = "app-token"


LOCAL = "conv_" + "e" * 32


class FakeChannel(BaseHTTPRequestHandler):
    calls: list[tuple[str, str, str, bytes]] = []

    def _record(self, method: str) -> bytes:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        FakeChannel.calls.append((method, self.path, self.headers.get("Authorization", ""), body))
        return body

    def do_GET(self) -> None:
        self._answer("GET")

    def _answer(self, method: str) -> None:
        self._record(method)
        told: dict[str, object] = {"models": [{"id": "codex:m"}], "default": "codex:m"}
        if self.path.endswith("/sessions"):
            told = {
                "sessions": [
                    {"key": "local", "session_id": LOCAL, "model": "gateway-chat:m"},
                    {"key": "new", "session_id": ""},
                ]
            }
        payload = json.dumps(told).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:
        self._record("POST")
        if self.path.endswith("/busy/messages"):
            payload = (
                b'{"error": {"code": "busy", "message": "one turn at a time", "retryable": true}}'
            )
            self.send_response(409)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for frame in (
            'event: start\ndata: {"key": "k"}\n\n',
            ": ping\n\n",
            'event: done\ndata: {"output": {"reply": "hi"}}\n\n',
        ):
            self.wfile.write(frame.encode())
            self.wfile.flush()

    def do_DELETE(self) -> None:
        self._answer("DELETE")

    def log_message(self, format: str, *args: object) -> None:
        pass


def serve(httpd: ThreadingHTTPServer) -> None:
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()


class ServerCase(unittest.TestCase):
    """The server against a scripted channel and a scripted session manager."""

    def setUp(self) -> None:
        FakeChannel.calls = []
        self.channel = ThreadingHTTPServer(("127.0.0.1", 0), FakeChannel)
        serve(self.channel)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        settings = server.Settings(
            TOKEN,
            f"http://127.0.0.1:{self.channel.server_port}",
            CHANNEL_KEY,
            "chat",
            (sys.executable, str(FAKE)),
            self.scratch / "files",
            (sys.executable, str(FAKE), "transcribe"),
            (sys.executable, str(FAKE), "connectors"),
            speech_command=(sys.executable, str(FAKE), "speak"),
            limits_command=(sys.executable, str(FAKE), "limits"),
        )
        self.fake_calls = Path(scratch.name) / "calls"
        patcher = unittest.mock.patch.dict(
            os.environ, {"FAKE_AGENT_SESSIONS_CALLS": str(self.fake_calls)}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.api = server.build(settings, "127.0.0.1", 0)
        serve(self.api)
        self.base = f"http://127.0.0.1:{self.api.server_port}"

    def tearDown(self) -> None:
        for httpd in (self.api, self.channel):
            httpd.shutdown()
            httpd.server_close()

    def call(self, method: str, path: str, body: object = None, token: str | None = TOKEN):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, answer.headers.get("Content-Type", ""), answer.read().decode()
        except urllib.error.HTTPError as refused:
            with refused:
                return (
                    refused.code,
                    refused.headers.get("Content-Type", ""),
                    refused.read().decode(),
                )


class SessionsApiTest(ServerCase):
    def test_without_the_token_nothing_reaches_the_channel(self) -> None:
        """AC-1: no token, or a wrong one, is 401 and the channel is never called."""
        for token in (None, "wrong", TOKEN + "x"):
            status, _, _ = self.call("GET", "/v1/models", token=token)
            self.assertEqual(status, 401)
        self.assertEqual(FakeChannel.calls, [])
        # The control: with it, the call goes through.
        status, _, text = self.call("GET", "/v1/models")
        self.assertEqual((status, json.loads(text)["default"]), (200, "codex:m"))

    def test_health_needs_no_token(self) -> None:
        self.assertEqual(self.call("GET", "/health", token=None)[0], 200)

    def test_models_and_chats_go_to_the_profile_with_the_channel_key(self) -> None:
        self.call("GET", "/v1/models")
        self.call("GET", "/v1/chats")
        self.call("DELETE", "/v1/chats/chat-1")
        sent = [(m, p, a) for m, p, a, _ in FakeChannel.calls]
        self.assertEqual(
            sent,
            [
                ("GET", "/v1/apps/chat/models", f"Bearer {CHANNEL_KEY}"),
                ("GET", "/v1/apps/chat/sessions", f"Bearer {CHANNEL_KEY}"),
                ("DELETE", "/v1/apps/chat/sessions/chat-1", f"Bearer {CHANNEL_KEY}"),
            ],
        )

    def test_a_message_streams_the_channels_events_through(self) -> None:
        """AC-4: the body goes as sent; the event stream comes back whole, pings included."""
        body = {"text": "hello", "model": "codex:m", "history": []}
        status, kind, text = self.call("POST", "/v1/chats/chat-1/messages", body)
        self.assertEqual((status, kind), (200, "text/event-stream"))
        self.assertIn("event: start", text)
        self.assertIn('"reply": "hi"', text)
        self.assertEqual(json.loads(FakeChannel.calls[0][3]), body)

    def test_the_channels_refusal_is_passed_on(self) -> None:
        status, _, text = self.call("POST", "/v1/chats/busy/messages", {"text": "x"})
        self.assertEqual((status, json.loads(text)["error"]["code"]), (409, "busy"))

    def test_a_key_that_could_change_the_channel_url_is_refused(self) -> None:
        for key in ("..", "a%2F..%2Fx", "a.b", "x" * 65):
            status, _, _ = self.call("DELETE", f"/v1/chats/{key}")
            self.assertIn(status, (400, 404), key)
        self.assertEqual(FakeChannel.calls, [])

    def test_a_body_that_is_not_json_is_refused_before_the_channel(self) -> None:
        request = urllib.request.Request(
            self.base + "/v1/chats/c/messages",
            data=b"not json",
            method="POST",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(refused.exception.code, 400)
        self.assertEqual(FakeChannel.calls, [])

    def test_an_unreachable_channel_is_a_502_that_says_so(self) -> None:
        self.channel.shutdown()
        self.channel.server_close()
        status, _, text = self.call("GET", "/v1/models")
        self.assertEqual((status, json.loads(text)["error"]["code"]), (502, "channel_unreachable"))
        self.channel = ThreadingHTTPServer(("127.0.0.1", 0), FakeChannel)
        serve(self.channel)  # tearDown shuts it down; an unserved one would never return

    def machine_calls(self) -> list[list[str]]:
        if not self.fake_calls.exists():
            return []
        return [json.loads(line) for line in self.fake_calls.read_text().splitlines()]

    def test_every_session_on_the_machine_is_listed_without_its_process(self) -> None:
        """The app shows the machine's sessions; a process id is the machine's business."""
        status, _, text = self.call("GET", "/v1/sessions")
        sessions = json.loads(text)["sessions"]
        self.assertEqual(status, 200)
        self.assertEqual([s["sid"] for s in sessions], ["aaaa1111-x", "bbbb2222-y"])
        self.assertEqual(sessions[0]["title"], "fix the build")
        self.assertTrue(all("pid" not in s for s in sessions))
        # What still runs in it is said; one with nothing that runs says nothing of it.
        self.assertEqual([s.get("running") for s in sessions], [{"agents": 2, "commands": 1}, None])
        self.assertEqual(
            self.machine_calls(),
            [["--json", "sessions", "list", "--limit", str(server.LIST_LIMIT)]],
        )

    def test_a_sessions_history_is_read_with_a_limit(self) -> None:
        status, _, text = self.call("GET", "/v1/sessions/aaaa1111/history")
        self.assertEqual(status, 200)
        self.assertEqual([m["content"] for m in json.loads(text)["messages"]], ["hi", "hello"])
        self.assertEqual(
            self.machine_calls(),
            [["--json", "sessions", "history", "aaaa1111", "--limit", str(server.HISTORY_LIMIT)]],
        )

    def test_a_session_at_work_is_stopped_and_one_that_is_not_says_so(self) -> None:
        self.assertEqual(self.call("POST", "/v1/sessions/aaaa1111/stop?close=1")[0], 200)
        self.assertEqual(
            self.machine_calls(),
            [["--json", "sessions", "stop", "aaaa1111", "--confirm-prod-write"]],
        )
        status, _, text = self.call("POST", "/v1/sessions/bbbb2222/stop")
        self.assertEqual((status, json.loads(text)["error"]["message"]), (409, "it is not working"))

    def test_closing_is_done_only_when_the_session_is_open_no_more(self) -> None:
        """Rule: the command succeeds and answers in words also when it refuses, so a refusal
        would read as done: what is open is asked again."""
        status, _, text = self.call("POST", "/v1/sessions/dddd4444-w/close")
        self.assertEqual((status, json.loads(text)["result"]), (200, "close dddd4444-w done"))
        self.assertEqual(
            self.machine_calls()[0],
            ["--json", "sessions", "close", "dddd4444-w", "--confirm-prod-write"],
        )
        self.assertEqual(self.machine_calls()[1][:4], ["--json", "sessions", "list", "--live"])
        status, _, text = self.call("POST", "/v1/sessions/ffff5555-v/close")
        self.assertEqual((status, json.loads(text)["error"]["message"]), (409, "it is a worker's"))
        self.assertEqual(self.call("POST", "/v1/sessions/zzzz9999/close")[0], 404)
        self.assertEqual(self.call("POST", "/v1/sessions/dddd4444-w/close", token=None)[0], 401)

    def test_a_closed_session_is_opened_in_a_terminal_and_one_open_is_refused(self) -> None:
        """Rule: a closed session can be opened again from the app, in a terminal on the machine,
        and the answer says where; one still open is refused with why, not reported opened."""
        status, _, text = self.call("POST", "/v1/sessions/dddd4444-w/open")
        self.assertEqual(
            (status, json.loads(text)["error"]["message"]), (409, "`dddd4444` is already open")
        )
        self.assertEqual(self.call("POST", "/v1/sessions/dddd4444-w/close")[0], 200)
        status, _, text = self.call("POST", "/v1/sessions/dddd4444-w/open")
        self.assertEqual(
            (status, json.loads(text)["result"]), (200, "tmux session claude-dddd4444")
        )
        self.assertIn(
            ["--json", "sessions", "open", "dddd4444-w", "--confirm-prod-write"],
            self.machine_calls(),
        )
        self.assertEqual(self.call("POST", "/v1/sessions/dddd4444-w/open", token=None)[0], 401)

    def test_what_runs_inside_a_session_is_listed_and_looked_at(self) -> None:
        """Rule: an id goes to the command only when it is one: never an option or a path."""
        status, _, text = self.call("GET", "/v1/sessions/aaaa1111/inside")
        self.assertEqual(status, 200)
        rows = json.loads(text)["inside"]
        self.assertEqual([r["kind"] for r in rows], ["agent", "command"])
        _, _, text = self.call("GET", f"/v1/sessions/aaaa1111/inside/{rows[1]['id']}")
        self.assertEqual(json.loads(text)["output"], "12 passed\n")
        asked = self.machine_calls()
        self.assertEqual(asked[1], ["--json", "sessions", "inside", "aaaa1111", "b5c6d7e8"])
        self.assertEqual(self.call("GET", "/v1/sessions/--all/inside")[0], 400)
        self.assertEqual(self.call("GET", "/v1/sessions/aaaa1111/inside/..%2Fx")[0], 404)
        self.assertEqual(self.call("GET", "/v1/sessions/zzzz9999/inside")[0], 404)
        self.assertEqual(self.call("GET", "/v1/sessions/aaaa1111/inside", token=None)[0], 401)

    def test_what_a_session_is_doing_streams_and_the_watcher_goes_with_the_app(self) -> None:
        """Each change arrives as it happens; leaving stops the watcher, or they would pile up."""
        started: list[subprocess.Popen[str]] = []
        real = subprocess.Popen

        def note(*args: Any, **kwargs: Any) -> Any:
            started.append(real(*args, **kwargs))
            return started[-1]

        with (
            unittest.mock.patch.object(server, "PING_SECONDS", 0.2),
            unittest.mock.patch.object(server.subprocess, "Popen", side_effect=note),
        ):
            request = urllib.request.Request(
                f"{self.base}/v1/sessions/aaaa1111/activity",
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            answer = urllib.request.urlopen(request, timeout=10)
            got: list[dict[str, Any]] = []
            while len(got) < 2:
                line = answer.readline().decode()
                if line.startswith("data: "):
                    got.append(json.loads(line[6:]))
            self.assertIsNone(started[0].poll())  # still watching
            answer.close()
            deadline = time.time() + 5
            while started[0].poll() is None and time.time() < deadline:
                time.sleep(0.05)
        self.assertEqual([one["steps"][-1]["text"] for one in got], ["Run the checks", "/p/app.py"])
        self.assertIsNotNone(started[0].poll())

    def _listen(self, last: str = "") -> Any:
        headers = {"Authorization": f"Bearer {TOKEN}", **({"Last-Event-ID": last} if last else {})}
        request = urllib.request.Request(f"{self.base}/v1/sessions/events", headers=headers)
        return urllib.request.urlopen(request, timeout=10)

    @staticmethod
    def _frames(answer: Any, count: int) -> list[tuple[str, dict[str, Any]]]:
        got: list[tuple[str, dict[str, Any]]] = []
        number = ""
        while len(got) < count:
            line = answer.readline().decode()
            if line.startswith("id: "):
                number = line[4:].strip()
            elif line.startswith("data: "):
                got.append((number, json.loads(line[6:])))
                number = ""
        return got

    def test_every_listener_hears_one_session_manager_that_ends_with_the_last(self) -> None:
        """Rule: the changes of every session come from one ``sessions events`` for all who listen,
        each change with its row as the list gives it; it starts with the first listener and ends
        with the last, or one would run per phone, or forever. Measured on 2026-12-24: the list
        was read again every 30 s while it was in front, and was stale otherwise."""
        started: list[subprocess.Popen[str]] = []
        real = subprocess.Popen

        def note(*args: Any, **kwargs: Any) -> Any:
            started.append(real(*args, **kwargs))
            return started[-1]

        # A listener that went away is noticed at the next ping.
        with (
            unittest.mock.patch.dict(os.environ, {"FAKE_AGENT_SESSIONS_EVENT": "1"}),
            unittest.mock.patch.object(server, "PING_SECONDS", 0.2),
            unittest.mock.patch.object(server.subprocess, "Popen", side_effect=note),
        ):
            one = self._listen()
            first = self._frames(one, 2)
            other = self._listen()
            self.assertEqual(len(started), 1)  # the second listener shares it
            last = first[-1][0]
            again = self._listen(last="1")
            [(number, missed)] = self._frames(again, 1)  # what came after 1, kept
            self.assertEqual((number, missed["change"]), (last, "message"))
            for answer in (one, other, again):
                answer.close()
            deadline = time.time() + 5
            while started[0].poll() is None and time.time() < deadline:
                time.sleep(0.05)
        self.assertEqual([e["change"] for _, e in first], ["resync", "message"])
        row = first[1][1]["row"]
        self.assertEqual((row["title"], row["open"]), ("fix the build", True))
        self.assertNotIn("pid", row)  # its process id stays on the machine, as in the list
        self.assertIsNotNone(started[0].poll())
        self.assertEqual(self.call("GET", "/v1/sessions/events", token=None)[0], 401)

    def test_one_that_comes_back_too_late_reads_the_list_again(self) -> None:
        """Rule: a listener that asks for events no longer kept is told ``resync``, not given a
        gap: it would show a list that missed a change."""
        with unittest.mock.patch.dict(os.environ, {"FAKE_AGENT_SESSIONS_EVENT": "1"}):
            first = self._listen()
            self._frames(first, 2)  # it runs, and has said its own resync already
        answer = self._listen(last="99999")
        [(number, said)] = self._frames(answer, 1)
        for one in (first, answer):
            one.close()
        self.assertEqual((number, said["change"]), ("", "resync"))

    def test_a_session_is_renamed_on_one_line_or_says_why_not(self) -> None:
        """A name that looks like an option is still the name; a refusal is not a success."""
        status, _, text = self.call("PUT", "/v1/sessions/aaaa1111/name", {"name": " --new\n name "})
        self.assertEqual((status, json.loads(text)["name"]), (200, "--new name"))
        self.assertEqual(
            self.machine_calls(),
            [
                [
                    "--json",
                    "sessions",
                    "rename",
                    "--confirm-prod-write",
                    "aaaa1111",
                    "--",
                    "--new name",
                ]
            ],
        )
        status, _, text = self.call("PUT", "/v1/sessions/aaaa1111/name", {"name": "refuse me"})
        self.assertEqual((status, json.loads(text)["error"]["code"]), (409, "not_renamed"))
        self.assertIn("worker", json.loads(text)["error"]["message"])
        for bad in ({}, {"name": " "}, {"name": 3}, {"name": "x" * 101}, ["x"]):
            self.assertEqual(self.call("PUT", "/v1/sessions/aaaa1111/name", bad)[0], 400, bad)
        self.assertEqual(
            self.call("PUT", "/v1/sessions/aaaa1111/name", {"name": "x"}, token=None)[0], 401
        )
        self.assertEqual(len(self.machine_calls()), 2)

    def wait_start(self, key: str) -> dict[str, Any]:
        for _ in range(100):
            found = json.loads(self.call("GET", f"/v1/starts/{key}")[2])
            if found["state"] != "sending":
                return found
            time.sleep(0.05)
        raise AssertionError("never finished")

    def test_a_session_starts_only_in_a_folder_its_engine_trusts(self) -> None:
        """Otherwise the token would be worth any folder on the machine."""
        good = {
            "engine": "claude",
            "cwd": "/home/u/code/shop",
            "text": "-- fix it",
            "model": "opus",
        }
        status, _, text = self.call("POST", "/v1/sessions", good)
        self.assertEqual(status, 202)
        self.assertEqual(self.wait_start(json.loads(text)["id"])["sid"], "aaaa1111-x")
        new = [c for c in self.machine_calls() if c[2] == "new"]
        self.assertEqual(
            new,
            [
                [
                    "--json",
                    "sessions",
                    "new",
                    "--plain",
                    "--engine",
                    "claude",
                    "--cwd",
                    "/home/u/code/shop",
                    "--terminal",
                    "tmux",
                    "--model",
                    "opus",
                    "--confirm-prod-write",
                    "--",
                    "-- fix it",
                ]
            ],
        )
        for bad in (
            {"cwd": "/etc"},
            {"cwd": "/home/u/code/site"},
            {"cwd": "/home/u/code/shop/.."},
            {"engine": "--all"},
            {"engine": ""},
        ):
            self.assertEqual(self.call("POST", "/v1/sessions", {**good, **bad})[0], 403, bad)
        for bad in ({"text": " "}, {"text": 3}, {"model": "--x"}, {"cwd": ["a"]}):
            self.assertEqual(self.call("POST", "/v1/sessions", {**good, **bad})[0], 400, bad)
        self.assertEqual(self.call("POST", "/v1/sessions", good, token=None)[0], 401)
        self.assertEqual(self.call("GET", "/v1/folders", token=None)[0], 401)
        self.assertEqual(len([c for c in self.machine_calls() if c[2] == "new"]), 1)

    def test_a_start_that_fails_says_why(self) -> None:
        _, _, text = self.call(
            "POST", "/v1/sessions", {"engine": "claude", "cwd": "/home/u/code/shop", "text": "fail"}
        )
        found = self.wait_start(json.loads(text)["id"])
        self.assertEqual((found["state"], found["result"]), ("failed", "no terminal here"))

    def test_an_open_session_is_not_reported_deleted_and_goes_when_told_to_close(self) -> None:
        """The refusal came as words in a success, and the app said it was done."""
        for method, path in (
            ("DELETE", "/v1/sessions/dddd4444"),
            ("POST", "/v1/sessions/dddd4444/archive"),
        ):
            status, _, text = self.call(method, path)
            self.assertEqual((status, json.loads(text)["error"]["code"]), (409, "refused"))
            self.assertIn("still open", json.loads(text)["error"]["message"])
            self.assertEqual(self.call(method, path + "?close=1")[0], 200)
        self.assertEqual(["--close" in c for c in self.machine_calls()], [False, True, False, True])

    def test_a_watch_of_an_unknown_session_says_why(self) -> None:
        _, _, text = self.call("GET", "/v1/sessions/zzzz9999/activity")
        self.assertIn("event: error", text)
        self.assertIn("session not found", text)
        self.assertEqual(self.call("GET", "/v1/sessions/--all/activity")[0], 400)

    def test_an_unknown_session_is_404_and_a_failure_502_with_its_reason(self) -> None:
        status, _, text = self.call("GET", "/v1/sessions/zzzz9999/history")
        self.assertEqual((status, json.loads(text)["error"]["code"]), (404, "unknown_session"))
        self.assertIn("session not found", json.loads(text)["error"]["message"])
        status, _, text = self.call("GET", "/v1/sessions/broken1/history")
        error = json.loads(text)["error"]
        self.assertEqual((status, error["code"]), (502, "sessions_failed"))
        self.assertIn("something broke", error["message"])

    def test_an_id_that_could_be_an_option_never_reaches_the_command(self) -> None:
        """A sid is passed as an argument: `--all` or `-x` must not become a flag."""
        for sid in ("--all", "-x12", "abc", "a/b", "a%20b", "x" * 65):
            status, _, _ = self.call("GET", f"/v1/sessions/{sid}/history")
            self.assertIn(status, (400, 404), sid)
        self.assertEqual(self.machine_calls(), [])

    def test_the_machine_sessions_need_the_token(self) -> None:
        """Every route that reads or changes a machine session is behind the token."""
        for method, path in (
            ("GET", "/v1/sessions"),
            ("GET", "/v1/sessions/aaaa1111/history"),
            ("GET", "/v1/sessions/aaaa1111/activity"),
            ("POST", "/v1/sessions/aaaa1111/archive"),
            ("POST", "/v1/sessions/aaaa1111/compact"),
            ("DELETE", "/v1/sessions/aaaa1111"),
        ):
            self.assertEqual(self.call(method, path, token=None)[0], 401, path)
        self.assertEqual(self.machine_calls(), [])

    def test_the_archived_sessions_are_their_own_list(self) -> None:
        status, _, text = self.call("GET", "/v1/sessions?archived=1")
        self.assertEqual(
            (status, [s["sid"] for s in json.loads(text)["sessions"]]), (200, ["cccc3333-z"])
        )
        self.assertIn("--archived", self.machine_calls()[0])

    def test_each_action_runs_its_confirmed_command_and_says_what_happened(self) -> None:
        """The app asked for it, so the write is confirmed; nothing else is ever run."""
        for method, path, verb in (
            ("POST", "/v1/sessions/aaaa1111/archive", "archive"),
            ("POST", "/v1/sessions/cccc3333/unarchive", "unarchive"),
            ("POST", "/v1/sessions/aaaa1111/compact", "send"),
            ("DELETE", "/v1/sessions/bbbb2222", "delete"),
        ):
            status, _, text = self.call(method, path)
            self.assertEqual(status, 200, path)
            self.assertIn(f"{verb} ", json.loads(text)["result"])
        calls = self.machine_calls()
        self.assertEqual([c[2] for c in calls], ["archive", "unarchive", "send", "delete"])
        self.assertTrue(all("--confirm-prod-write" in c for c in calls))
        self.assertEqual(calls[2][3:5], ["aaaa1111", "compact"])

    def wait_sent(self, sid: str) -> dict:
        for _ in range(100):
            state = json.loads(self.call("GET", f"/v1/sessions/{sid}/messages")[2])
            if state["state"] != "sending":
                return state
            time.sleep(0.1)
        self.fail("the message never finished")

    def test_a_message_starts_at_once_and_its_outcome_is_read_after(self) -> None:
        """The answer can take minutes: 202 now, the outcome on the same path."""
        self.assertEqual(
            json.loads(self.call("GET", "/v1/sessions/aaaa1111/messages")[2])["state"], "none"
        )
        status, _, text = self.call(
            "POST", "/v1/sessions/aaaa1111/messages", {"text": "slow hello"}
        )
        self.assertEqual((status, json.loads(text)["state"]), (202, "sending"))
        state = self.wait_sent("aaaa1111")
        self.assertEqual((state["state"], state["result"]), ("done", "answered: slow hello"))
        sent = self.machine_calls()[0]
        self.assertEqual(sent[-3:], ["aaaa1111", "--", "slow hello"])
        self.assertIn("--confirm-prod-write", sent)
        self.assertIn("--plain", sent)

    def test_a_second_message_while_the_first_is_on_its_way_is_refused(self) -> None:
        self.assertEqual(
            self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "slow one"})[0], 202
        )
        status, _, text = self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "two"})
        self.assertEqual((status, json.loads(text)["error"]["code"]), (409, "busy"))
        self.wait_sent("aaaa1111")
        # The control: once it is done, the next one goes.
        self.assertEqual(
            self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "three"})[0], 202
        )
        self.wait_sent("aaaa1111")

    def test_a_message_that_starts_with_a_dash_stays_a_message(self) -> None:
        """`--` ends the options, so `--all` cannot become a flag of the command."""
        self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "--all please"})
        self.assertEqual(self.wait_sent("aaaa1111")["result"], "answered: --all please")

    def test_a_failed_message_says_why(self) -> None:
        self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "fail now"})
        state = self.wait_sent("aaaa1111")
        self.assertEqual((state["state"], state["result"]), ("failed", "claude timed out (900s)"))

    def test_an_empty_or_oversized_message_is_refused_before_the_command(self) -> None:
        for body in ({"text": "  "}, {"text": "x" * (server.MAX_TEXT + 1)}, {}, ["text"]):
            self.assertEqual(
                self.call("POST", "/v1/sessions/aaaa1111/messages", body)[0], 400, body
            )
        self.assertEqual(
            self.call("POST", "/v1/sessions/aaaa1111/messages", {"text": "hi"}, token=None)[0], 401
        )
        self.assertEqual(self.machine_calls(), [])

    def test_an_action_on_an_unknown_session_is_404(self) -> None:
        status, _, text = self.call("DELETE", "/v1/sessions/zzzz9999")
        self.assertEqual((status, json.loads(text)["error"]["code"]), (404, "unknown_session"))

    def test_an_action_never_takes_an_id_that_could_be_an_option(self) -> None:
        for sid in ("--all", "-x12", "abc"):
            self.assertIn(self.call("POST", f"/v1/sessions/{sid}/archive")[0], (400, 404), sid)
            self.assertIn(self.call("DELETE", f"/v1/sessions/{sid}")[0], (400, 404), sid)
        self.assertIn(self.call("POST", "/v1/sessions/aaaa1111/send")[0], (404,))
        self.assertEqual(self.machine_calls(), [])

    def test_a_slow_session_manager_is_cut_off_with_a_504(self) -> None:
        """Every wait has a limit: a hung command answers 504, it does not hold the app."""
        with unittest.mock.patch.object(server, "SESSIONS_TIMEOUT", 1):
            status, _, text = self.call("GET", "/v1/sessions/slow1234/history")
        self.assertEqual((status, json.loads(text)["error"]["code"]), (504, "sessions_timeout"))

    def test_a_missing_session_manager_says_which_variable_fixes_it(self) -> None:
        self.api.RequestHandlerClass.settings = server.Settings(
            TOKEN, "http://127.0.0.1:1", CHANNEL_KEY, "chat", ("/nonexistent/agent-sessions",)
        )
        status, _, text = self.call("GET", "/v1/sessions")
        error = json.loads(text)["error"]
        self.assertEqual((status, error["code"]), (502, "sessions_unavailable"))
        self.assertIn("SESSIONS_API_SESSIONS_COMMAND", error["message"])

    def commands(self) -> list[list[str]]:
        """What was run; what was given to a command's input is not one."""
        calls = [json.loads(line) for line in self.fake_calls.read_text().splitlines()]
        return [c for c in calls if c[0] != "stdin"]

    def test_a_client_with_a_name_asks_everything_with_it(self) -> None:
        """Rule: one call without the name would show what the rest hide. Control: no name, and
        nothing is added."""
        handler = self.api.RequestHandlerClass
        sid = "a" * 8
        asked = (
            ("GET", "/v1/sessions", None),
            ("GET", "/v1/folders", None),
            ("GET", f"/v1/sessions/{sid}/history", None),
            ("GET", f"/v1/sessions/{sid}/activity", None),
            ("POST", f"/v1/sessions/{sid}/messages", {"text": "hola"}),
            ("POST", f"/v1/sessions/{sid}/stop", None),
            ("PUT", f"/v1/sessions/{sid}/name", {"name": "otro"}),
            ("POST", f"/v1/sessions/{sid}/mode", {"mode": "plan"}),
            (
                "POST",
                f"/v1/sessions/{sid}/answer",
                {"id": "toolu_1", "answers": [{"choices": [0], "text": ""}]},
            ),
        )
        for client in ("phone", ""):
            handler.settings = dataclasses.replace(handler.settings, client=client)
            self.fake_calls.unlink(missing_ok=True)
            for method, path, body in asked:
                self.call(method, path, body)
            self.wait_for(lambda: len(self.commands()) >= len(asked))
            calls = self.commands()
            named = [c[c.index("sessions") :][:3] == ["sessions", "--as", "phone"] for c in calls]
            self.assertEqual(set(named), {bool(client)}, calls)

    def test_the_event_stream_asks_as_the_client_too(self) -> None:
        """Rule: the events are a listing of their own; started without the name, a client's
        stream told every project's sessions (found in review). Control: no name, none added."""
        started: list[list[str]] = []

        class Child:
            stdout = io.StringIO("")

        def popen(command: list[str], **_kw: Any) -> Child:
            started.append(command)
            return Child()

        for client, words in (("phone", ["sessions", "--as", "phone"]), ("", ["sessions"])):
            given = dataclasses.replace(self.api.RequestHandlerClass.settings, client=client)
            hub = server.Hub(["agent-sessions"], None, given.sessions)
            with (
                unittest.mock.patch.object(server.subprocess, "Popen", popen),
                unittest.mock.patch.object(hub, "_read"),
            ):
                hub._start()
            self.assertEqual(started[-1], ["agent-sessions", "--json", *words, "events"])

    # --- files, skills, connectors, models ------------------------------------------

    def wait_for(self, met) -> None:
        end = time.monotonic() + 5
        while not (self.fake_calls.exists() and met()):
            self.assertLess(time.monotonic(), end, "it never happened")
            time.sleep(0.02)

    def upload(self, name: str, data: bytes, kind: str = "application/octet-stream"):
        request = urllib.request.Request(
            f"{self.base}/v1/files?name={urllib.parse.quote(name)}",
            data=data,
            method="POST",
            headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": kind},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            with refused:
                return refused.code, json.loads(refused.read())

    def sent(self) -> list[list[str]]:
        return [json.loads(line) for line in self.fake_calls.read_text().splitlines()]

    def test_a_file_stays_in_its_own_folder_whatever_it_is_called(self) -> None:
        """Rule: the name comes from a phone; it must not choose where the file goes."""
        for name in ("../../evil.txt", "/etc/passwd", "a b;$(x).txt", "-rf", "...", ""):
            status, kept = self.upload(name, b"hello")
            self.assertEqual(status, 201, name)
            [stored] = [
                p
                for p in (self.scratch / "files" / kept["id"]).iterdir()
                if p.name != ".about.json"
            ]
            self.assertEqual(stored.read_bytes(), b"hello")
            self.assertRegex(stored.name, r"^[\w(][\w.()-]*$")
            self.assertNotIn("path", kept)
        self.assertEqual({p.name for p in self.scratch.iterdir()} - {"calls"}, {"files"})

    def test_an_attached_file_goes_by_its_path_and_the_model_with_it(self) -> None:
        kept = self.upload("plan.txt", b"one", "text/plain")[1]
        status, _, _ = self.call(
            "POST",
            "/v1/sessions/bbbb2222-y/messages",
            {"text": "read it", "files": [kept["id"]], "model": "opus"},
        )
        self.assertEqual(status, 202)
        self.wait_for(lambda: any("send" in c for c in self.sent()))
        [command] = [c for c in self.sent() if "send" in c]
        self.assertEqual(command[command.index("--model") + 1], "opus")
        self.assertIn("read it\n\nAttached files, on this computer:\n- ", command[-1])
        self.assertIn(f"{kept['id']}/plan.txt (text/plain, 0.1 kB)", command[-1])

    def test_files_alone_are_a_message_and_a_lost_one_is_said(self) -> None:
        kept = self.upload("a.txt", b"one")[1]
        self.assertEqual(
            self.call(
                "POST", "/v1/sessions/bbbb2222-y/messages", {"text": "", "files": [kept["id"]]}
            )[0],
            202,
        )
        for bad in (["0" * 16], ["../../x"], "no", [kept["id"]] * 11):
            status, _, text = self.call(
                "POST", "/v1/sessions/cccc3333-y/messages", {"text": "x", "files": bad}
            )
            self.assertEqual(status, 400, text)
        self.assertEqual(self.call("DELETE", f"/v1/files/{kept['id']}")[0], 200)
        self.assertEqual(
            self.call(
                "POST", "/v1/sessions/cccc3333-y/messages", {"text": "x", "files": [kept["id"]]}
            )[0],
            400,
        )

    def test_a_chat_has_the_texts_put_in_its_message_and_the_pictures_named(self) -> None:
        """Rule: a chat's model opens no files. What cannot be shown to it is refused, not sent
        as if it could read it."""
        note, shot = (
            self.upload("note.md", "año".encode())[1],
            self.upload("shot.png", b"\x89PNG\0")[1],
        )
        body = {"text": "look", "model": "claude:opus", "files": [note["id"], shot["id"]]}
        self.assertEqual(self.call("POST", "/v1/chats/c1/messages", body)[0], 200)
        said = json.loads(FakeChannel.calls[-1][3])
        self.assertNotIn("files", said)
        self.assertIn("- note.md:\n\n~~~~\naño\n~~~~", said["text"])
        self.assertRegex(said["text"], r"a picture: @/\S+/shot\.png")
        before = len(FakeChannel.calls)
        status, _, text = self.call(
            "POST", "/v1/chats/c1/messages", {**body, "model": "gateway-chat:local"}
        )
        self.assertEqual((status, json.loads(text)["error"]["code"]), (400, "no_sight"))
        binary = self.upload("a.bin", b"\0\1\2")[1]
        self.assertEqual(
            self.call("POST", "/v1/chats/c1/messages", {**body, "files": [binary["id"]]})[0], 400
        )
        self.assertEqual(len(FakeChannel.calls), before)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_recording_is_transcribed_and_a_video_gets_frames(self) -> None:
        sound, film = self.scratch / "a.wav", self.scratch / "a.mp4"
        for source, target in (
            ("sine=duration=1", sound),
            ("testsrc=duration=2:size=320x240:rate=10", film),
        ):
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(target)],
                check=True,
                timeout=60,
            )
        status, kept = self.upload("voice note.wav", sound.read_bytes(), "audio/wav")
        self.assertEqual(
            (status, kept["said"], kept["seconds"]), (201, "hello from the recording", 1.0)
        )
        status, video = self.upload("film.mp4", film.read_bytes(), "video/mp4")
        self.assertEqual(status, 201)
        self.call(
            "POST",
            "/v1/sessions/bbbb2222-y/messages",
            {"text": "see", "files": [kept["id"], video["id"]]},
        )
        self.wait_for(lambda: any("send" in c for c in self.sent()))
        [command] = [c for c in self.sent() if "send" in c]
        self.assertIn("What is said in it: hello from the recording", command[-1])
        self.assertIn("frame-1.jpg", command[-1])

    def test_without_a_transcriber_a_recording_says_so(self) -> None:
        """Control: nothing pretends to have heard it."""
        import chat_files as files

        kept = files.Files(self.scratch / "other").keep(io.BytesIO(b"x"), 1, "a.m4a", "audio/mp4")
        self.assertEqual(kept.said, "")
        self.assertIn("not transcribed", files.for_session("", [kept]))

    def test_old_files_go_and_new_ones_stay(self) -> None:
        import chat_files as files

        kept = [self.upload(n, b"x")[1]["id"] for n in ("old", "new")]
        about = self.scratch / "files" / kept[0] / ".about.json"
        os.utime(about, (1, 1))
        (self.scratch / "files" / "not-ours").mkdir()
        files.Files(self.scratch / "files").sweep()
        self.assertEqual(
            {p.name for p in (self.scratch / "files").iterdir()}, {kept[1], "not-ours"}
        )

    def hear(self, data: bytes, kind: str):
        request = urllib.request.Request(
            f"{self.base}/v1/hear",
            data=data,
            method="POST",
            headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": kind},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            with refused:
                return refused.code, json.loads(refused.read())

    def test_a_spoken_turn_is_heard_and_nothing_of_it_stays(self) -> None:
        """Rule: voice mode's turn comes back as words and the recording is gone (no files of a
        conversation are kept for it). Controls: what is no recording, too large a one, and a
        server with no transcriber are each refused with their own code."""
        self.assertEqual(
            self.hear(b"sound", "audio/mp4"), (200, {"text": "hello from the recording"})
        )
        [heard] = [c for c in self.sent() if c[:1] == ["transcribe"]]
        self.assertTrue(heard[1].endswith("/turn.m4a"))
        self.assertFalse(Path(heard[1]).exists())
        self.assertEqual(self.hear(b"x", "text/plain")[1]["error"]["code"], "bad_sound")
        with unittest.mock.patch("chat_files.MOST_HEARD", 3):
            self.assertEqual(self.hear(b"four", "audio/wav")[0], 413)
        with unittest.mock.patch.object(self.api.RequestHandlerClass.files, "transcriber", ()):
            status, said = self.hear(b"sound", "audio/wav")
        self.assertEqual((status, said["error"]["code"]), (501, "no_ear"))

    def test_too_large_a_file_is_refused_before_it_is_read(self) -> None:
        with unittest.mock.patch("chat_files.MAX_FILE", 3):
            self.assertEqual(self.upload("a", b"four")[0], 413)

    def test_the_models_of_a_place_and_its_default(self) -> None:
        status, _, text = self.call("GET", "/v1/session-models?engine=claude&cwd=/home/u/code/shop")
        self.assertEqual(
            (status, json.loads(text)["default"], json.loads(text)["models"][1]["id"]),
            (200, "opus", "qwen:30b"),
        )
        self.assertEqual(self.call("GET", "/v1/session-models?engine=claude&cwd=here")[0], 400)

    def test_an_open_session_is_given_another_model_or_effort(self) -> None:
        """Rule: a refusal is said, a closed one is told apart, and nothing that could be an
        option or a second line reaches the command."""
        put = lambda sid, body: self.call("PUT", f"/v1/sessions/{sid}/model", body)  # noqa: E731
        status, _, text = put("dddd4444-w", {"model": "opus", "effort": "low"})
        self.assertEqual(
            (status, json.loads(text)), (200, {"open": True, "result": "Set model to Opus"})
        )
        [command] = [c for c in self.sent() if "switch" in c]
        self.assertEqual(
            (command[command.index("--model") + 1], command[command.index("--effort") + 1]),
            ("opus", "low"),
        )
        self.assertEqual(json.loads(put("bbbb2222-y", {"model": "opus"})[2])["open"], False)
        status, _, text = put("dddd4444-w", {"effort": "xhigh"})
        self.assertEqual((status, json.loads(text)["error"]["message"]), (409, "it is at work"))
        for bad in (
            {},
            {"model": "--x"},
            {"effort": "low\n/exit"},
            {"effort": "--x"},
            {"model": 3},
        ):
            self.assertEqual(put("dddd4444-w", bad)[0], 400, bad)

    def test_a_codex_permission_is_allowed_or_refused_for_the_call_asked(self) -> None:
        """Rule: a Codex session's open permission is answered from here for the call named, and
        an id is never read as an option. Controls: one no longer asked is refused, and a bad body
        runs nothing."""

        def post(body: object) -> tuple[int, dict[str, Any]]:
            status, _, text = self.call("POST", "/v1/sessions/bbbb2222-y/permission", body)
            return status, json.loads(text)

        status, told = post({"id": "toolu_ask", "allow": True})
        self.assertEqual(
            (status, told["allowed"], told["result"]), (200, True, "Allowed, this once.")
        )
        status, told = post({"id": "toolu_ask", "allow": False})
        self.assertEqual((status, told["allowed"]), (200, False))
        flags = [c for c in self.sent() if "approve" in c]
        self.assertEqual(
            [("--allow" in c, "--deny" in c) for c in flags], [(True, False), (False, True)]
        )
        status, told = post({"id": "toolu_old", "allow": True})
        self.assertEqual((status, told["error"]["code"]), (409, "refused"))
        before = len(self.sent())
        for bad in (
            {},
            {"id": "toolu_ask"},
            {"id": "toolu_ask", "allow": "yes"},
            {"id": "--allow", "allow": True},
            {"id": "", "allow": True},
        ):
            self.assertEqual(post(bad)[0], 400, bad)
        self.assertEqual(len(self.sent()), before)

    def test_a_form_is_answered_by_its_id_and_the_words_are_not_arguments(self) -> None:
        """Rule: what a person writes goes to the program's input, since any process can read
        arguments; and one that stayed half way is told apart, since it must not be sent again.
        Control: a good one is done."""

        def post(body: object) -> tuple[int, dict[str, Any]]:
            status, _, text = self.call("POST", "/v1/sessions/dddd4444-w/answer", body)
            return status, json.loads(text)

        answers = [{"choices": [0], "text": ""}, {"choices": [0, 2], "text": "own words"}]
        status, told = post({"id": "toolu_1", "answers": answers, "other": 1})
        self.assertEqual((status, told["result"]), (200, "Answered."))
        [given] = [c[1] for c in self.sent() if c[0] == "stdin"]
        self.assertEqual(given, {"id": "toolu_1", "answers": answers})
        self.assertFalse([c for c in self.sent() if c[0] != "stdin" and "own words" in str(c)])
        for form, code in (("toolu_old", "refused"), ("toolu_half", "half_answered")):
            status, told = post({"id": form, "answers": answers})
            self.assertEqual((status, told["error"]["code"]), (409, code))
        before = len(self.sent())
        for bad in (
            {},
            {"id": "toolu_1", "answers": []},
            {"id": "", "answers": answers},
            {"id": "toolu_1", "answers": [{"choices": [], "text": " "}]},
            {"id": "toolu_1", "answers": [{"choices": [True], "text": ""}]},
            {"id": "toolu_1", "answers": [{"choices": [-1], "text": ""}]},
            {"id": "toolu_1", "answers": [{"choices": [], "text": "x" * 1001}]},
            {"id": "toolu_1", "answers": ["yes"]},
        ):
            self.assertEqual(post(bad)[0], 400, bad)
        self.assertEqual(len(self.sent()), before)

    def test_a_session_is_never_put_where_it_asks_nobody(self) -> None:
        """Rule, the owner's: from here a session goes between the modes that ask or check; the
        ones that ask nobody are only for how it is started. Control: an allowed one goes through,
        and one that did not change is not told as done."""

        def post(body: object) -> tuple[int, dict[str, Any]]:
            status, _, text = self.call("POST", "/v1/sessions/dddd4444-w/mode", body)
            return status, json.loads(text)

        status, told = post({"mode": "plan"})
        self.assertEqual((status, told["mode"]), (200, "plan"))
        status, told = post({"mode": "manual"})
        self.assertEqual((status, told["error"]["message"]), (409, "a dialog is open in it"))
        before = len(self.sent())
        for bad in ("dontAsk", "bypassPermissions", "--x", "", None, ["plan"]):
            self.assertEqual(post({"mode": bad})[0], 400, bad)
        self.assertEqual(len(self.sent()), before)

    def test_the_skills_of_a_place(self) -> None:
        status, _, text = self.call("GET", "/v1/skills?engine=claude&cwd=/home/u/code/shop")
        self.assertEqual((status, json.loads(text)["skills"][0]["call"]), (200, "/deploy"))
        self.assertEqual(self.call("GET", "/v1/skills?engine=--x&cwd=/a")[0], 400)

    def test_connectors_are_shown_and_switched_only_where_trusted(self) -> None:
        """Rule: this door opens a service to a project, so only one the person already trusted,
        and only one exact address; a refusal of the program is not shown as done."""
        here = "/v1/connectors?engine=claude&cwd=/home/u/code/shop"
        rows = json.loads(self.call("GET", here)[2])["connectors"]
        self.assertEqual(
            [(r["name"], r["on"], r["switchable"]) for r in rows], [("Mail", False, True)]
        )
        url = "https://mail.example.com/mcp"
        self.assertEqual(self.call("PUT", here, {"url": url, "on": True})[0], 200)
        self.assertIn(f"--on={url}", self.sent()[-1])
        self.assertEqual(
            self.call("PUT", here, {"url": "https://stuck.example.com/mcp", "on": False})[0], 409
        )
        for path, body, code in (
            ("/v1/connectors?engine=claude&cwd=/etc", {"url": url, "on": True}, 403),
            ("/v1/connectors?engine=codex&cwd=/home/u/code/shop", {"url": url, "on": True}, 400),
            (here, {"url": "https://*/*", "on": True}, 400),
            (here, {"url": url, "on": "yes"}, 400),
        ):
            self.assertEqual(self.call("PUT", path, body)[0], code, (path, body))


class ChatTest(ServerCase):
    """A chat is a session of the program that answers it: nothing of it is kept here."""

    def sent(self) -> dict[str, object]:
        return json.loads(FakeChannel.calls[-1][3])

    def test_a_model_that_remembers_nothing_is_given_its_conversation_back(self) -> None:
        """Rule: read from the program's own transcript, as it was said: no context, the reply out
        of its object, and no question left without an answer. Control: an agent remembers."""
        self.call(
            "POST", "/v1/chats/local/messages", {"text": "and now?", "model": "gateway-chat:m"}
        )
        self.assertEqual(
            self.sent()["history"],
            [
                {"role": "user", "content": "what is it?"},
                {"role": "assistant", "content": "a **cart**"},
            ],
        )
        self.call("POST", "/v1/chats/local/messages", {"text": "and now?", "model": "claude:haiku"})
        self.assertNotIn("history", self.sent())

    def test_a_chat_that_begins_has_nothing_to_give_back(self) -> None:
        self.call("POST", "/v1/chats/new/messages", {"text": "hi", "model": "gateway-chat:m"})
        self.assertNotIn("history", self.sent())

    def test_the_list_says_which_sessions_are_chats(self) -> None:
        """Rule: a row with ``chat`` (its key and its model) is written
        to through the channel, and any other is not."""
        kept = {
            "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee": {
                "model": "gateway-chat:m",
                "at": 3.0,
                "messages": [
                    {
                        "role": "user",
                        "content": "what is it?\n\nContext (JSON, from the application):\n{}",
                    }
                ],
            }
        }
        file = self.scratch / "chats.json"
        file.write_text(json.dumps(kept))
        with unittest.mock.patch.dict(os.environ, {"FAKE_CHATS": str(file)}):
            listed = json.loads(self.call("GET", "/v1/sessions")[2])["sessions"]
        self.assertEqual(
            [(one["title"], one["chat"]) for one in listed][-2:],
            [("write tests", None), ("what is it?", {"key": "local", "model": "gateway-chat:m"})],
        )

    def test_a_channel_that_is_down_does_not_hide_the_sessions(self) -> None:
        self.channel.shutdown()
        self.channel.server_close()
        self.assertEqual(self.call("GET", "/v1/sessions")[0], 200)
        self.channel = ThreadingHTTPServer(("127.0.0.1", 0), FakeChannel)
        serve(self.channel)


class SettingsTest(unittest.TestCase):
    def test_each_required_variable_is_named_when_unset(self) -> None:
        """AC-2: no default channel, no default token."""
        full = {
            "SESSIONS_API_TOKEN": "t",
            "SESSIONS_API_CHANNEL_URL": "http://127.0.0.1:1",
            "SESSIONS_API_CHANNEL_KEY": "k",
        }
        for name in full:
            with self.assertRaises(server.Unconfigured) as missing:
                server.Settings.from_environ({**full, name: " "})
            self.assertEqual(str(missing.exception), name)
        self.assertEqual(server.Settings.from_environ(full).profile, "chat")
        self.assertEqual(server.Settings.from_environ(full).sessions_command, ("agent-sessions",))
        named = server.Settings.from_environ(
            {**full, "SESSIONS_API_SESSIONS_COMMAND": "/x/agent-sessions --quiet"}
        )
        self.assertEqual(named.sessions_command, ("/x/agent-sessions", "--quiet"))


class SpeechCase(ServerCase):
    def test_an_answer_is_read_in_parts_each_made_once_and_kept(self) -> None:
        """Rule: ``POST /v1/speech`` gives the parts of an answer, without its code; each part's
        sound is made by the voice when it is asked for, and the second time it is the kept one."""
        status, _, body = self.call(
            "POST",
            "/v1/speech",
            {"text": "The tests pass.\n\n```sh\nmake check\n```\n\nLas pruebas pasan."},
        )
        self.assertEqual(status, 200)
        parts = json.loads(body)["parts"]
        self.assertEqual(
            [(one["text"], one["lang"]) for one in parts],
            [("The tests pass.", "en"), ("Las pruebas pasan.", "es")],
        )
        asked = urllib.request.Request(
            f"{self.base}/v1/speech/{parts[1]['id']}", headers={"Authorization": f"Bearer {TOKEN}"}
        )
        with urllib.request.urlopen(asked, timeout=10) as answer:
            kind, sound = answer.headers.get("Content-Type"), answer.read()
        self.assertEqual(kind, "audio/wav")
        self.assertTrue(sound.startswith(b"RIFF"))
        self.assertIn(b"es:Las pruebas pasan.", sound)
        kept = self.scratch / "speech" / f"{parts[1]['id']}.wav"
        kept.write_bytes(b"RIFF kept")
        self.assertEqual(self.call("GET", f"/v1/speech/{parts[1]['id']}")[2], "RIFF kept")
        # Control: a part never split here is not made, and the voice's failure is said.
        self.assertEqual(self.call("GET", f"/v1/speech/{'0' * 32}")[0], 404)
        failing = json.loads(self.call("POST", "/v1/speech", {"text": "It cannot be said."})[2])
        status, _, body = self.call("GET", f"/v1/speech/{failing['parts'][0]['id']}")
        self.assertEqual(status, 502)
        self.assertIn("no voice for that", body)

    def test_without_a_voice_nothing_is_read_and_it_says_which_variable(self) -> None:
        """Rule: refuse rather than guess. No voice set is ``501``, naming what sets one; a text
        that is not one is ``400``."""
        self.api.RequestHandlerClass.voice = server.speech.Voice((), self.scratch / "none")  # type: ignore[attr-defined]
        status, _, body = self.call("POST", "/v1/speech", {"text": "hello"})
        self.assertEqual(status, 501)
        self.assertIn("SESSIONS_API_SPEECH_COMMAND", body)
        self.assertEqual(self.call("POST", "/v1/speech", {"text": " "})[0], 400)
        self.assertEqual(self.call("POST", "/v1/speech", {"text": "hi", "lang": "fr"})[0], 400)
        self.assertEqual(self.call("POST", "/v1/speech", {"text": "hi"}, token="wrong")[0], 401)


class LimitsCase(ServerCase):
    def test_the_plans_limits_are_given_with_the_servers_clock(self) -> None:
        """Rule: each window as ``plan-limits`` read it, a reset one with no percent, and the
        server's ``now``: the phone's clock may be off, and an age is told from the server's."""
        before = time.time()
        status, _, body = self.call("GET", "/v1/limits")
        self.assertEqual(status, 200)
        given = json.loads(body)
        self.assertEqual(
            [(one["sensor"], one["percent"]) for one in given["limits"]],
            [("claude.week", 45.0), ("codex.week", 8.0), ("codex.5h", None)],
        )
        self.assertGreaterEqual(given["now"], before)
        with unittest.mock.patch.dict(os.environ, {"FAKE_LIMITS_FAIL": "1"}):
            self.assertEqual(self.call("GET", "/v1/limits")[0], 502)
        # Control: none set is said, and names what sets it.
        handler = self.api.RequestHandlerClass
        handler.settings = dataclasses.replace(handler.settings, limits_command=())  # type: ignore[attr-defined]
        status, _, body = self.call("GET", "/v1/limits")
        self.assertEqual(status, 501)
        self.assertIn("SESSIONS_API_LIMITS_COMMAND", body)


if __name__ == "__main__":
    unittest.main()
