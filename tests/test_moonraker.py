"""Клиент Moonraker против HTTP-сервера из stdlib."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from neptune3_screen.moonraker import Moonraker, MoonrakerError


class Handler(BaseHTTPRequestHandler):
    requests: ClassVar[list[tuple[str, str]]] = []

    def log_message(self, format: str, *args) -> None:
        pass

    def reply(self, body: bytes, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self.requests.append(("GET", self.path))
        path = self.path.split("?")[0]
        if path == "/server/info":
            self.result({"warnings": ["old option"], "klippy_state": "ready"})
        elif path == "/slow":
            time.sleep(1)
            self.result({})
        elif path == "/garbage":
            self.reply(b"<html>")
        else:
            self.reply(b'{"error": {"code": 404, "message": "not found"}}', 404)

    def do_POST(self) -> None:
        self.requests.append(("POST", self.path))
        self.result("ok")

    def result(self, value) -> None:
        self.reply(json.dumps({"result": value}).encode())


@pytest.fixture
def moonraker():
    Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield Moonraker(f"http://127.0.0.1:{server.server_port}/", timeout=0.3)
    server.shutdown()
    server.server_close()


def test_server_info_and_reboot(moonraker):
    assert asyncio.run(moonraker.server_info())["warnings"] == ["old option"]
    asyncio.run(moonraker.reboot())
    assert ("POST", "/machine/reboot") in Handler.requests


def test_http_error(moonraker):
    with pytest.raises(MoonrakerError, match="404"):
        asyncio.run(moonraker.request("GET", "/missing"))


def test_timeout_is_unavailable(moonraker):
    with pytest.raises(MoonrakerError):
        asyncio.run(moonraker.request("GET", "/slow"))


def test_garbage_is_unavailable(moonraker):
    with pytest.raises(MoonrakerError):
        asyncio.run(moonraker.request("GET", "/garbage"))


def test_nothing_listening():
    with socket_free_port() as port:
        client = Moonraker(f"http://127.0.0.1:{port}", timeout=0.3)
    with pytest.raises(MoonrakerError):
        asyncio.run(client.server_info())


class socket_free_port:
    """Порт, на котором точно никто не слушает: занять и отпустить."""

    def __enter__(self) -> int:
        import socket

        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        return self.sock.getsockname()[1]

    def __exit__(self, *exc) -> None:
        self.sock.close()
