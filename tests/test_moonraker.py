"""Клиент Moonraker против HTTP-сервера из stdlib."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from neptune3_screen.moonraker import Moonraker, MoonrakerError

SYSTEM_INFO = {
    "system_info": {
        "network": {
            "lo": {"ip_addresses": [{"family": "ipv4", "address": "127.0.0.1"}]},
            "wlan0": {
                "ip_addresses": [
                    {"family": "ipv6", "address": "fe80::1", "is_link_local": True},
                    {
                        "family": "ipv4",
                        "address": "192.168.8.191",
                        "is_link_local": False,
                    },
                ]
            },
        }
    }
}
METADATA = {
    "estimated_time": 2520,
    "filament_weight_total": 12.3,
    "thumbnails": [
        {"width": 300, "height": 300, "relative_path": ".thumbs/cube-300x300.png"}
    ],
}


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
        if path == "/server/files/list":
            self.result([{"path": "cube.gcode", "modified": 1000.0, "size": 10}])
        elif path == "/server/files/metadata":
            if "missing" in self.path:
                self.reply(b'{"error": {"code": 404, "message": "not found"}}', 404)
            else:
                self.result(METADATA)
        elif path == "/server/history/list":
            self.result(
                {
                    "count": 1,
                    "jobs": [{"filename": "cube.gcode", "status": "cancelled"}],
                }
            )
        elif path == "/machine/system_info":
            self.result(SYSTEM_INFO)
        elif path == "/server/info":
            self.result({"warnings": ["old option"], "klippy_state": "ready"})
        elif path == "/slow":
            time.sleep(1)
            self.result({})
        elif path == "/garbage":
            self.reply(b"<html>")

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


def test_files_and_metadata(moonraker):
    files = asyncio.run(moonraker.files())
    assert files[0]["path"] == "cube.gcode"
    meta = asyncio.run(moonraker.metadata("cube v2.gcode"))
    assert meta["estimated_time"] == 2520
    assert ("GET", "/server/files/metadata?filename=cube+v2.gcode") in Handler.requests


def test_history_newest_first(moonraker):
    jobs = asyncio.run(moonraker.history(5))
    assert jobs[0]["status"] == "cancelled"
    assert ("GET", "/server/history/list?limit=5&order=desc") in Handler.requests


def test_ip_skips_loopback_and_link_local(moonraker):
    assert asyncio.run(moonraker.ip()) == "192.168.8.191"


def test_server_info_and_reboot(moonraker):
    assert asyncio.run(moonraker.server_info())["warnings"] == ["old option"]
    asyncio.run(moonraker.reboot())
    assert ("POST", "/machine/reboot") in Handler.requests


def test_missing_file_is_error(moonraker):
    with pytest.raises(MoonrakerError, match="404"):
        asyncio.run(moonraker.metadata("missing.gcode"))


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
        asyncio.run(client.files())


class socket_free_port:
    """Порт, на котором точно никто не слушает: занять и отпустить."""

    def __enter__(self) -> int:
        import socket

        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        return self.sock.getsockname()[1]

    def __exit__(self, *exc) -> None:
        self.sock.close()
