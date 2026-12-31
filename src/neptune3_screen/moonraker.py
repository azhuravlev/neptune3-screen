"""Клиент HTTP API Moonraker на urllib: запрос в потоке, ответ — поле `result`.

Любая ошибка сети, таймаут, HTTP-ошибка или битый ответ — `MoonrakerError`:
экран показывает «Moonraker unavailable», печать идёт через Klipper.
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

    async def files(self) -> list[dict]:
        """Файлы в gcodes: path, modified, size."""
        return await self.request("GET", "/server/files/list", root="gcodes")

    async def metadata(self, filename: str) -> dict:
        """Время, вес, слои и миниатюры файла (`thumbnails`: width, height, relative_path)."""
        return await self.request("GET", "/server/files/metadata", filename=filename)

    async def history(self, limit: int = 20) -> list[dict]:
        """Последние печати, новые первыми: filename, status, end_time, print_duration."""
        result = await self.request(
            "GET", "/server/history/list", limit=limit, order="desc"
        )
        return result["jobs"]

    async def server_info(self) -> dict:
        """Состояние Moonraker: warnings, failed_components, версия."""
        return await self.request("GET", "/server/info")

    async def ip(self) -> str | None:
        """Первый IPv4 хоста не на loopback и не link-local."""
        info = await self.request("GET", "/machine/system_info")
        network = info["system_info"].get("network", {})
        for name, interface in network.items():
            if name == "lo":
                continue
            for address in interface.get("ip_addresses", []):
                if address.get("family") == "ipv4" and not address.get("is_link_local"):
                    return address["address"]
        return None

    async def reboot(self) -> None:
        await self.request("POST", "/machine/reboot")
