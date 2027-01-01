"""Экран целиком: разделы-миксины, загрузка и цикл обновления.

Адреса кнопок и страницы стоковой прошивки экрана взяты из Marlin
`extui/elegoo_neptune_3/neptune3_tft.cpp`.
"""

import asyncio
import logging

from .calibration import Calibration
from .core import (
    ACTIVE_PRINT,
    DEFAULT_PRESETS,
    INTERFACE,
    GcodeDone,
    Handler,
    display_name,
    service_version,
)
from .dashboard import Dashboard
from .messages import Messages
from .objects import Objects
from .prepare import Prepare
from .printing import Printing
from .settings import Settings
from .tune import Tune

__all__ = ["DEFAULT_PRESETS", "GcodeDone", "Screen", "display_name", "service_version"]

log = logging.getLogger(__name__)

KEY_BED_LEVEL = 0x1044  # опросы страниц: pretemp (11) и сердцебиение boot (12)
FIRMWARE_REQUIRED = "Screen firmware n3s-3 required"


class Screen(
    Dashboard, Printing, Tune, Objects, Prepare, Calibration, Messages, Settings
):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.load_state()

    def register(self) -> dict[int, Handler]:
        return {KEY_BED_LEVEL: self.on_poll}

    def on_poll(self, value: int) -> bool:
        if value == 11:
            self.show_pretemps()
        elif value == 12:
            # boot 20 с не слышит хост и шлёт сердцебиение: остановить ожидание, догрузить
            if self.booted:
                self.send("tm0.en=0")
                self.send("va0.val=0")
                self.send("tm1.en=1")
        else:
            return False
        return True

    def refresh(self) -> None:
        if self.print_state() == "printing":
            self.update_layer()
        self.show_page()
        # n3s-3 не гасит экран, пока printing=1
        self.send(f"printing={int(self.print_state() in ACTIVE_PRINT)}")

    async def boot(self) -> None:
        self.booted = self.blocked = False
        self.interface = 0  # своя прошивка ответит на page boot нажатием 0x4202
        self.send("page boot")
        for percent in range(101):
            if percent == 50 and not self.interface:
                # сразу после сброса MCU ответ на первый page boot теряется; экран и так на boot
                self.send("page boot")
            self.send(f"boot.j0.val={percent}")
            await asyncio.sleep(self.boot_step_delay)
        if self.interface < INTERFACE:
            log.warning("screen firmware n3s-3 required (interface %d)", self.interface)
            self.send(f'boot.t0.txt="{FIRMWARE_REQUIRED}"')
            self.blocked = True
            return
        self.finish_boot()

    def finish_boot(self) -> None:
        self.send("page main")
        self.show_macros()
        self.booted = True
        self.check_warnings()
        if self.moonraker is not None:
            self.spawn(self.fetch_history())  # Print again после перезапуска Klipper
            self.spawn(self.fetch_moonraker_warnings())
        webhooks = self.status.get("webhooks", {})
        if webhooks.get("state", "ready") != "ready":
            self.show_shutdown(webhooks.get("state_message", ""))
        elif self.print_state() in ACTIVE_PRINT:
            self.show_print_start()

    async def run(self) -> None:
        await self.boot()
        while True:
            if self.booted:
                self.refresh()
            await asyncio.sleep(self.refresh_interval)
