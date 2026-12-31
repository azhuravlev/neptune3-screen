"""Сообщения: консоль и макросы (прошивка KlipperLCD), страницы ошибок Klipper."""

import logging

from .core import ACTIVE_PRINT, KEY_NUMBER, Core, Handler
from .protocol import Console

log = logging.getLogger(__name__)

KEY_CONSOLE = 0x4201  # прошивка KlipperLCD: текст консоли и кнопка «назад»

# Подстрока ошибки Klipper -> страница экрана; порядок важен
SHUTDOWN_PAGES = (
    ("extruder not heating", "err_nozzleheat"),
    ("heater_bed not heating", "err_bedheat"),
    ("ADC out of range", "err_heatfail"),
)


class Messages(Core):
    def register(self) -> dict[int, Handler]:
        return {KEY_CONSOLE: self.on_console_back}

    def show_shutdown(self, message: str) -> None:
        """Klipper ушёл в shutdown/error: страница ошибки, если есть подходящая."""
        for needle, page in SHUTDOWN_PAGES:
            if needle in message:
                self.send(f"page {page}")
                return

    def set_macros(self, objects: list[str]) -> None:
        """Имена из objects/list: `gcode_macro <имя>`, служебные `_…` скрыты."""
        names = [o.split(" ", 1)[1] for o in objects if o.startswith("gcode_macro ")]
        self.all_macros = set(names)
        self.macros = [n for n in names if not n.startswith("_")]

    def show_macros(self) -> None:
        """Список макросов страницы macro, строки через CR LF."""
        self.send('macro.cb0.path=""')
        for i, name in enumerate(self.macros):
            sep = "\r\n" if i else ""
            self.send(f'macro.cb0.path+="{sep}{name}"')

    def show_console(self, line: str) -> None:
        """Новая строка консоли встаёт сверху, как у KlipperLCD."""
        line = line.replace('"', "'").replace("\n", "\r\n")
        self.send(f'console.buf.txt="{line}\r\n"')
        self.send("console.buf.txt+=console.slt0.txt")
        self.send("console.slt0.txt=console.buf.txt")

    def on_console(self, event: Console) -> None:
        if event.addr == KEY_NUMBER:
            self.on_number(event.text)
            return
        if event.addr != KEY_CONSOLE:
            log.info("unsupported console addr=0x%04X %r", event.addr, event.text)
            return
        self.show_console(f"> {event.text}")
        self.gcode(event.text)

    def on_console_back(self, value: int) -> bool:
        if value != 1:
            return False
        active = self.print_state() in ACTIVE_PRINT
        self.send("page printpause" if active else "page main")
        return True

    def on_gcode_output(self, response: str) -> None:
        """Ответ Klipper из gcode/subscribe_output; ошибки тоже приходят сюда (`!! …`)."""
        if not self.booted or ("B:" in response and "T0:" in response):
            return
        # Многострочный ответ помечает "// " каждую строку
        response = response.replace("// ", "").replace("echo: ", "")
        self.show_console(f"< {response}")
