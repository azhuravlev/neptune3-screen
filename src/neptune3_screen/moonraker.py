"""Клиент HTTP API Moonraker на urllib: запрос в потоке, ответ — поле `result`.

Нужен только для перезагрузки хоста и предупреждений самого Moonraker;
остальное сервис берёт у Klipper и с диска. Любая ошибка сети, таймаут,
HTTP-ошибка или битый ответ — `MoonrakerError`.
"""

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class MoonrakerError(Exception):
    pass


class Moonraker:
    def __init__(
        self, url: str = "http://127.0.0.1:7125", timeout: float = 5.0
    ) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, params: dict | None = None) -> Any:
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)["result"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            # URLError/HTTPError/таймаут — OSError, битый JSON — ValueError
            raise MoonrakerError(f"{method} {path}: {e}") from e

    async def request(self, method: str, path: str, **params) -> Any:
        return await asyncio.to_thread(self._request, method, path, params)

    async def server_info(self) -> dict:
        """Состояние Moonraker: warnings, failed_components, версия."""
        return await self.request("GET", "/server/info")

    async def reboot(self) -> None:
        await self.request("POST", "/machine/reboot")
