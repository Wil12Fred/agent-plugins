"""The package on its own: a clean venv with nothing of ours but opscore, against a stub."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

APPS = Path(__file__).parents[2]
NAME = "transbank-sandbox"
MODULES = ("agent_sessions", "slackbridge", "totalpass", "transbank_sandbox", "mercadopago_sandbox")


def answer(path: str) -> Any:
    return {"buy_order": "o", "details": [{"response_code": 0, "status": "AUTHORIZED"}]}


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv is not installed")
    target = tmp_path_factory.mktemp("alone") / "venv"
    subprocess.run([uv, "venv", "-q", str(target)], check=True)
    python = target / "bin" / "python"
    paths = [str(APPS / "opscore"), str(APPS / NAME)]
    subprocess.run([uv, "pip", "install", "-q", "--python", str(python), *paths], check=True)
    return target


class Stub(BaseHTTPRequestHandler):
    """The service, on this machine. Never the vendor's, sandbox included."""

    seen: list[tuple[str, str, bytes]] = []

    def _answer(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        self.seen.append((self.command, self.path, self.rfile.read(size)))
        body = json.dumps(answer(self.path)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _answer

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def stub() -> Iterator[str]:
    Stub.seen.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def call(venv: Path, home: Path, *argv: str, **env: str) -> tuple[int, Any]:
    done = subprocess.run(
        [str(venv / "bin" / NAME), "--json", *argv],
        capture_output=True,
        text=True,
        env={"HOME": str(home), "PATH": os.environ["PATH"], **env},
        cwd=home,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def test_nothing_else_of_ours_is_installed(venv: Path) -> None:
    """Rule: the product stands alone. Control: the package itself is importable."""
    probe = "import sys, importlib.util as u; print([n for n in sys.argv[1:] if u.find_spec(n)])"
    found = subprocess.run(
        [str(venv / "bin" / "python"), "-c", probe, *MODULES, "terminals", "agent_sessions"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout.strip() == f"['{NAME.replace('-', '_')}']"


def test_configuration_works(venv: Path, tmp_path: Path) -> None:
    assert call(venv, tmp_path, "config", "show")[0] == 0
    assert call(venv, tmp_path, "config", "example")[0] == 0


def test_it_reads_and_writes_over_a_real_connection(venv: Path, stub: str, tmp_path: Path) -> None:
    env = {
        "TRANSBANK_SANDBOX_BASE_URL": stub,
        "TRANSBANK_SANDBOX_ONECLICK_CODE": "000000000001",
        "TRANSBANK_SANDBOX_API_SECRET": "a-test",
        "TRANSBANK_SANDBOX_TBK_USER": "a-user",
    }
    code, out = call(venv, tmp_path, "oneclick", "status", "o", **env)
    assert code == 0 and out["data"]["approved"] is True
    charge = ["oneclick", "authorize", "o", "--username", "u", "--detail", "000000000002:d:100"]
    assert call(venv, tmp_path, *charge, **env)[0] == 5
    assert call(venv, tmp_path, *charge, "--dry-run", **env)[1]["data"]["dry_run"] is True
    assert len(Stub.seen) == 1
    assert call(venv, tmp_path, *charge, "--confirm-prod-write", **env)[0] == 0
    assert Stub.seen[1][0] == "POST" and b'"amount": 100,' in Stub.seen[1][2]


def test_production_is_refused(venv: Path, tmp_path: Path) -> None:
    env = {"TRANSBANK_SANDBOX_BASE_URL": "https://webpay3g.transbank.cl"}
    assert call(venv, tmp_path, "oneclick", "status", "o", **env)[0] == 2
    assert call(venv, tmp_path, "cards")[0] == 0
