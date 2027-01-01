"""Страница dialog: заголовок, текст и до трёх кнопок.

Через неё идут подтверждения и диалоги макросов.

Поля dialog локальные: сервис шлёт их, когда страница сообщит о показе
(0x4203 = 12). После кнопки или закрытия экран возвращается туда, откуда
диалог открыли.
"""

from collections.abc import Callable
from dataclasses import dataclass

from .core import TEXT, TILE, Core, Handler

DIALOG_PAGE = 12
KEY_DIALOG = 0x5004
BUTTONS = 3
ONE_LINE = str.maketrans({'"': "'", "\n": " "})  # текст поля без переносов


@dataclass
class Button:
    label: str
    color: int = TILE
    action: Callable[[], None] | None = None


class Dialog(Core):
    dialog_title = ""
    dialog_text = ""
    dialog_buttons: list[Button] = []  # noqa: RUF012 — заменяется целиком в ask()
    dialog_back: int | None = None  # страница, откуда открыли

    def register(self) -> dict[int, Handler]:
        return {KEY_DIALOG: self.on_dialog}

    def pages(self) -> dict:
        return {DIALOG_PAGE: self.show_dialog}

    def ask(self, title: str, text: str, buttons: list[Button]) -> None:
        self.dialog_title, self.dialog_text = title, text
        self.dialog_buttons = buttons[:BUTTONS]
        if self.page != DIALOG_PAGE:
            self.dialog_back = self.page
        self.send("page dialog")

    def show_dialog(self) -> None:
        self.send(f'dialog.ttitle.txt="{self.dialog_title.translate(ONE_LINE)}"')
        self.send(f'dialog.ttext.txt="{self.dialog_text.translate(ONE_LINE)}"')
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
