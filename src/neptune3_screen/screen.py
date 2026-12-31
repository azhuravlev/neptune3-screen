"""Экран целиком: разделы-миксины, загрузка и цикл обновления.

Адреса кнопок и страницы стоковой прошивки экрана взяты из Marlin
`extui/elegoo_neptune_3/neptune3_tft.cpp`.
"""

import asyncio

from .core import (
    ACTIVE_PRINT,
    DEFAULT_PRESETS,
    GcodeDone,
    Handler,
    display_name,
    service_version,
)
from .messages import Messages
from .prepare import Prepare
from .printing import Printing
from .settings import Settings

__all__ = ["DEFAULT_PRESETS", "GcodeDone", "Screen", "display_name", "service_version"]

KEY_BED_LEVEL = 0x1044  # опросы страниц: pretemp (11) и сердцебиение boot (12)


class Screen(Printing, Prepare, Messages, Settings):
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
        self.show_sensor()
        # своя прошивка не гасит экран, пока printing=1; стоковая отбросит команду
        self.send(f"printing={int(self.print_state() in ACTIVE_PRINT)}")
        if self.print_state() in ACTIVE_PRINT:
            self.show_print_data()

    async def boot(self) -> None:
        self.booted = False
        self.own_firmware = False  # своя прошивка ответит на page boot нажатием 0x4202
        self.send("page boot")
        self.send(f'information.sversion.txt="{service_version()}"')
        for percent in range(101):
            if percent == 50 and not self.own_firmware:
                # сразу после сброса MCU ответ на первый page boot теряется; экран и так на boot
                self.send("page boot")
            self.send(f"boot.j0.val={percent}")
            await asyncio.sleep(self.boot_step_delay)
        self.send("page main")
        self.show_macros()
        self.booted = True
        if self.print_state() in ACTIVE_PRINT:
            self.show_print_start()

    async def run(self) -> None:
        await self.boot()
        while True:
            self.refresh()
            await asyncio.sleep(self.refresh_interval)
