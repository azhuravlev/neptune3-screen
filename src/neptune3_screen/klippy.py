"""Клиент API-сокета Klipper: JSON-сообщения, разделённые байтом 0x03."""

import asyncio
import base64
import itertools
import json
from typing import Any

ETX = b"\x03"


class KlippyError(Exception):
    pass


class KlippyClient:
    """Запросы с id ждут ответа; сообщения без id (подписки) идут в `notifications`.

    После разрыва соединения в `notifications` кладётся `None`, ожидающие запросы
    получают `ConnectionError`.
    """

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.reader = reader
        self.writer = writer
        self.ids = itertools.count(1)
        self.pending: dict[int, asyncio.Future] = {}
        self.notifications: asyncio.Queue[dict | None] = asyncio.Queue()
        self.read_task = asyncio.create_task(self._read_loop())

    @classmethod
    async def connect(cls, path: str) -> "KlippyClient":
        reader, writer = await asyncio.open_unix_connection(path)
        return cls(reader, writer)

    async def request(self, method: str, params: dict | None = None) -> Any:
        if self.read_task.done():
            raise ConnectionError("klippy connection closed")
        req_id = next(self.ids)
        future = asyncio.get_running_loop().create_future()
        self.pending[req_id] = future
        msg = {"id": req_id, "method": method, "params": params or {}}
        self.writer.write(json.dumps(msg).encode() + ETX)
        await self.writer.drain()
        return await future

    async def send_screen(self, bridge: str, data: bytes) -> None:
        params = {"name": bridge, "data": base64.b64encode(data).decode("ascii")}
        await self.request("serial_bridge/send", params)

    async def close(self) -> None:
        self.read_task.cancel()
        self.writer.close()

    async def _read_loop(self) -> None:
        try:
            while True:
                raw = await self.reader.readuntil(ETX)
                msg = json.loads(raw[:-1])
                future = self.pending.pop(msg.get("id"), None)
                if future is None:
                    self.notifications.put_nowait(msg)
                elif future.done():
                    pass
                elif "error" in msg:
                    future.set_exception(KlippyError(msg["error"].get("message")))
                else:
                    future.set_result(msg.get("result"))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("klippy connection closed"))
            self.pending.clear()
            self.notifications.put_nowait(None)
