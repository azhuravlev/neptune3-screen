"""Страница console: ввод G-кода с экрана и ответы Klipper, новые сверху."""

from collections import deque

from .core import KEY_CONSOLE, Handler, quoted
from .dialog import RESTART_TEXT, SAVING_TEXT
from .messages import Messages
from .protocol import Console
from .wrap import FIELDS, fit

CONSOLE_PAGE = 81  # «назад» — общий адрес 0x5008
OUTPUT = "console.slt0"
HISTORY = 50  # записей вывода
RESTARTS = {
    "SAVE_CONFIG": SAVING_TEXT,
    "RESTART": RESTART_TEXT,
    "FIRMWARE_RESTART": RESTART_TEXT,
}


class GcodeConsole(Messages):
    console_changed = False  # вывод новее показанного
    console_sending = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.console_log: deque[str] = deque(maxlen=HISTORY)  # новые первыми

    def page_keys(self) -> dict[int, Handler]:
        return {CONSOLE_PAGE: self.on_console_key}

    def pages(self) -> dict:
        return {CONSOLE_PAGE: self.show_console}

    def on_console_key(self, value: int) -> bool:
        if value != 0:
            return False
        self.send("page set")
        return True

    # Ввод

    def on_console(self, event: Console) -> None:
        if event.addr == KEY_CONSOLE and self.page == CONSOLE_PAGE:
            self.run_command(event.text.strip())
        else:
            super().on_console(event)

    def run_command(self, command: str) -> None:
        if not command:
            return
        restart = RESTARTS.get(command.split(maxsplit=1)[0].upper())
        if restart and self.busy():
            return
        self.console_add(f"> {command}")
        if restart:
            self.restart_wait(command, restart)
        else:
            self.gcode(command)

    # Вывод

    def console_add(self, response: str) -> None:
        lines = [
            line.removeprefix("// ").removeprefix("echo: ")
            for line in response.splitlines()
        ]
        self.console_log.appendleft("\n".join(lines))
        self.console_changed = True
        self.start_output()

    def show_console(self) -> None:
        if self.page_fresh:  # дальше вывод обновляет console_add
            self.console_changed = True
            self.start_output()

    def start_output(self) -> None:
        if self.page == CONSOLE_PAGE and not self.console_sending:
            self.console_sending = True
            self.spawn(self.send_output())

    async def send_output(self) -> None:
        """Одна отправка за раз: что пришло во время неё, уйдёт следующим кругом."""
        try:
            while self.console_changed and self.page == CONSOLE_PAGE:
                self.console_changed = False
                field = FIELDS[OUTPUT]
                # больше символов, чем байт в поле, всё равно не покажем
                text = "\n".join(self.console_log)[: field.size]
                await self.send_text(f"{OUTPUT}.txt", fit(quoted(text), field))
        finally:
            self.console_sending = False
