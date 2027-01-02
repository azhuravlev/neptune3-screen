"""Общие страницы: dialog (подтверждения и диалоги макросов), wait и autohome.

Поля страниц локальные: сервис шлёт их, когда страница сообщит о показе
(0x4203). После кнопки диалога или закрытия экран возвращается туда, откуда
диалог открыли.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from .core import ACTIVE_PRINT, TEXT, TILE, Core, Handler

DIALOG_PAGE, AUTOHOME_PAGE, WAIT_PAGE = 12, 13, 27
KEY_DIALOG = 0x5004
BUTTONS = 3
ONE_LINE = str.maketrans({'"': "'", "\n": " "})  # текст поля без переносов
NOT_WHILE_PRINTING = "Not available while printing"
RESTART_TEXT = "Klipper restarts..."
SAVING_TEXT = f"Saving.\\r{RESTART_TEXT}"


@dataclass
class Button:
    label: str
    color: int = TILE
    action: Callable[[], None] | None = None


class Dialog(Core):
    dialog_title = ""
    dialog_text = ""
    dialog_buttons: list[Button] = []  # noqa: RUF012 — заменяется целиком в ask()
    dialog_back: int | str | None = None  # страница (номер или имя), откуда открыли
    wait_text = ""
    wait_estop = False  # на wait видна E-stop: принтер движется
    restart_delay = 10.0  # с: за это время Klipper при перезапуске закроет сокет
    wait_restart = False  # wait до перезапуска Klipper: экран сам следит за временем

    def register(self) -> dict[int, Handler]:
        return {KEY_DIALOG: self.on_dialog}

    def page_keys(self) -> dict[int, Handler]:
        return {AUTOHOME_PAGE: self.on_estop_key}  # кнопки wait — Calibration

    def pages(self) -> dict:
        return {DIALOG_PAGE: self.show_dialog, WAIT_PAGE: self.show_wait}

    def ask(self, title: str, text: str, buttons: list[Button]) -> None:
        self.dialog_title, self.dialog_text = title, text
        self.dialog_buttons = buttons[:BUTTONS]
        if self.page != DIALOG_PAGE:
            self.dialog_back = self.page
        self.send("page dialog")

    def show_dialog(self) -> None:
        self.send(f'dialog.ttitle.txt="{self.dialog_title.translate(ONE_LINE)}"')
        self.put("dialog.ttext", self.dialog_text)
        for i in range(BUTTONS):
            name = f"b{i + 1}"
            if i < len(self.dialog_buttons):
                button = self.dialog_buttons[i]
                self.send(f'dialog.{name}.txt="{button.label.translate(ONE_LINE)}"')
                self.send(f"dialog.{name}.bco={button.color}")
                self.send(f"dialog.{name}.pco={TEXT}")
                self.send(f"vis {name},1")
            else:
                self.send(f"vis {name},0")

    def close_dialog(self) -> None:
        # dialog_back не сбрасывается: кнопка может сразу открыть следующий
        # диалог, пока экран ещё на dialog, и он должен вернуть туда же
        back = self.dialog_back
        self.send(f"page {back}" if back is not None else "page main")

    def on_dialog(self, value: int) -> bool:
        if value == 0:
            self.close_dialog()
        elif 1 <= value <= len(self.dialog_buttons):
            action = self.dialog_buttons[value - 1].action
            self.close_dialog()
            if action:
                action()
        else:
            return False
        return True

    def busy(self) -> bool:
        """Печать или пауза: homing, калибровка и перезапуск запрещены, экран
        объясняет."""
        if self.print_state() not in ACTIVE_PRINT:
            return False
        self.ask(
            NOT_WHILE_PRINTING, "Finish or cancel the print first.", [Button("OK")]
        )
        return True

    # Ожидание

    def on_estop_key(self, value: int) -> bool:
        if value != 2:
            return False
        self.emergency_stop()
        return True

    def home_all(self, back: str) -> None:
        """G28 под страницей autohome, затем страница back."""
        if self.busy():
            return
        self.send("page autohome")
        self.waited_gcode("G28", back)

    def waited_gcode(self, script: str, back: str) -> None:
        """Скрипт под уже открытой страницей ожидания, после него — страница back."""
        self.gcode(script, lambda: self.leave_wait(back), waited=True)

    def leave_wait(self, page: str) -> None:
        """Ожидание кончилось. Если открыт вопрос E-stop, запоздавший Cancel тоже
        ведёт на page, а не обратно на ожидание, которое уже некому закрыть."""
        self.dialog_back = page
        self.send(f"page {page}")

    def wait(
        self, text: str = "Please wait", *, estop: bool = False, restart: bool = False
    ) -> None:
        """Страница ожидания; поля уходят, когда она сообщит о показе."""
        self.wait_text, self.wait_estop, self.wait_restart = text, estop, restart
        if self.page == DIALOG_PAGE and self.dialog_back == WAIT_PAGE:
            return  # открыто подтверждение E-stop: не закрывать, оно вернёт на wait
        self.send("page wait")

    def show_wait(self) -> None:
        if not self.page_fresh:
            return
        self.put("wait.t1", self.wait_text)
        self.send(f"vis bestop,{int(self.wait_estop)}")
        if self.wait_restart:
            # хост пропадёт вместе с Klipper: через минуту экран сам скажет об этом
            self.send("tsave.en=1")

    def restart_wait(self, script: str, text: str) -> None:
        """Скрипт, который кончится перезапуском Klipper, под страницей wait."""
        self.wait(text, restart=True)
        self.gcode(script, lambda: self.spawn(self.no_restart()), waited=True)

    async def no_restart(self) -> None:
        """SAVE_CONFIG без изменений не перезапускает Klipper: уйти с wait.

        При перезапуске сеанс рвётся, и эта задача отменяется вместе с ним.
        """
        await asyncio.sleep(self.restart_delay)
        if self.page == WAIT_PAGE and self.wait_restart:
            self.send("page main")
