"""Фейковый klippy.sock: отвечает на нужные сервису методы и пишет, что получил."""

import asyncio
import base64
import json

# Методы API-сокета Klipper (klippy/webhooks.py), которыми пользуется сервис
KLIPPY_ENDPOINTS = {
    "emergency_stop",
    "gcode/restart",
    "gcode/firmware_restart",
    "gcode/script",
    "gcode/subscribe_output",
    "serial_bridge/subscribe",
}


class FakeKlippy:
    def __init__(self, path: str, status: dict | None = None) -> None:
        self.path = path
        self.state = "ready"
        self.status = status or {"webhooks": {"state": "ready"}}
        self.commands: list[str] = []
        self.gcodes: list[str] = []
        self.webhooks: list[str] = []  # emergency_stop и перезапуски
        self.gcode_errors: set[str] = set()
        self.objects: list[str] = ["webhooks", "gcode_macro PRINT_START"]
        # как экран отвечает на page boot: 2 — n3s-3, 1 — n3s-1/2, None — сток молчит
        self.interface: int | None = 2
        self.subscribed: dict[str, list[str]] = {}
        self.connections = 0
        self.writers: list[asyncio.StreamWriter] = []
        self.changed = asyncio.Event()
        self.server: asyncio.Server | None = None

    async def start(self) -> None:
        self.server = await asyncio.start_unix_server(self._handle, self.path)

    def close(self) -> None:
        if self.server:
            self.server.close()

    def drop_clients(self) -> None:
        for writer in self.writers:
            writer.close()
        self.writers.clear()

    def notify(self, msg: dict) -> None:
        for writer in self.writers:
            writer.write(json.dumps(msg).encode() + b"\x03")

    def touch(self, data: bytes) -> None:
        params = {"name": "screen", "data": base64.b64encode(data).decode()}
        self.notify({"method": "screen", "params": params})

    def gcode_output(self, response: str) -> None:
        self.notify({"method": "gcode", "params": {"response": response}})

    async def wait_for(self, predicate, timeout: float = 2.0) -> None:
        async def loop():
            while not predicate():
                self.changed.clear()
                await self.changed.wait()

        await asyncio.wait_for(loop(), timeout)

    async def _handle(self, reader, writer) -> None:
        self.connections += 1
        self.writers.append(writer)
        self.changed.set()
        try:
            while True:
                raw = await reader.readuntil(b"\x03")
                req = json.loads(raw[:-1])
                params = req.get("params", {})
                if params.get("script") in self.gcode_errors:
                    self.gcodes.append(params["script"])
                    # Klipper пишет ошибку и в вывод G-кода, и в ответ на запрос
                    self.gcode_output("!! rejected")
                    error = {"error": "WebRequestError", "message": "rejected"}
                    reply = {"id": req["id"], "error": error}
                else:
                    reply = {
                        "id": req["id"],
                        "result": self._dispatch(req["method"], params),
                    }
                writer.write(json.dumps(reply).encode())
                writer.write(b"\x03")
                self.changed.set()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass

    def _dispatch(self, method: str, params: dict) -> dict:
        if method == "info":
            return {"state": self.state}
        if method == "objects/query":
            settings = {
                "extruder": {"max_temp": 290.0, "rotation_distance": 7.866},
                "heater_bed": {"max_temp": 110.0},
            }
            return {"eventtime": 0.0, "status": {"configfile": {"settings": settings}}}
        if method == "objects/list":
            return {"objects": self.objects}
        if method == "objects/subscribe":
            self.subscribed = params["objects"]
            return {"eventtime": 0.0, "status": self.status}
        if method == "serial_bridge/send":
            data = base64.b64decode(params["data"])
            commands = [c.decode() for c in data.split(b"\xff\xff\xff")[:-1]]
            self.commands += commands
            if "page boot" in commands and self.interface is not None:
                self.touch(bytes.fromhex("5aa5068342020100") + bytes([self.interface]))
            return {"bytes_sent": len(data)}
        if method == "gcode/script":
            self.gcodes.append(params["script"])
        if method in ("emergency_stop", "gcode/restart", "gcode/firmware_restart"):
            self.webhooks.append(method)
        # имена Moonraker (printer/…) Klipper не знает: тест должен упасть
        assert method in KLIPPY_ENDPOINTS, f"klippy has no endpoint {method}"
        return {}
