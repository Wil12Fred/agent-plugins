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
NAME = "mercadopago-sandbox"
MODULES = ("totalpass", "transbank_sandbox", "mercadopago_sandbox")


def answer(path: str) -> Any:
    if path.endswith("/refunds"):
        return {"id": 1, "status": "approved"}
    return {"id": 1, "live_mode": False, "transaction_amount": "24.50"}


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
        "MERCADOPAGO_SANDBOX_BASE_URL": stub,
        "MERCADOPAGO_SANDBOX_ACCESS_TOKEN": "TEST-of-a-test",
    }
    code, out = call(venv, tmp_path, "payment", "show", "1", **env)
    assert code == 0 and out["data"]["transaction_amount"] == "24.50"
    refund = ["payment", "refund", "1", "--amount", "1.50"]
    assert call(venv, tmp_path, *refund, **env)[0] == 5
    assert call(venv, tmp_path, *refund, "--dry-run", **env)[1]["data"]["dry_run"] is True
    assert len(Stub.seen) == 1
    code, out = call(venv, tmp_path, *refund, "--confirm-prod-write", **env)
    assert code == 0 and out["data"]["approved"] is True
    assert Stub.seen[-1] == ("POST", "/v1/payments/1/refunds", b'{"amount": 1.50}')


def test_a_production_token_is_refused(venv: Path, tmp_path: Path) -> None:
    env = {"MERCADOPAGO_SANDBOX_ACCESS_TOKEN": "APP_USR-of-a-test"}
    assert call(venv, tmp_path, "payment", "show", "1", **env)[0] == 2
    assert call(venv, tmp_path, "outcomes")[0] == 0


def test_a_signature_made_here_is_verified_here(venv: Path, tmp_path: Path) -> None:
    env = {"MERCADOPAGO_SANDBOX_WEBHOOK_SECRET": "a-test"}
    header = call(venv, tmp_path, "webhook", "sign", "--data-id", "A1", **env)[1]["data"]
    verify = ["webhook", "verify", "--signature", header["x-signature"], "--data-id"]
    assert call(venv, tmp_path, *verify, "a1", **env)[0] == 0
    assert call(venv, tmp_path, *verify, "a2", **env)[0] == 3
