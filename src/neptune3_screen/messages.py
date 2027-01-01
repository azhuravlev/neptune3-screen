"""Сообщения: список макросов, журнал, диалоги action:prompt, страница error, E-stop."""

import logging

from .core import AMBER, BLUE, KEY_NUMBER, RED, TILE, Handler, page_count, scroll
from .dialog import DIALOG_PAGE, Button, Dialog
from .moonraker import MoonrakerError
from .protocol import Console

log = logging.getLogger(__name__)

JOURNAL_PAGE, ERROR_PAGE, MACRO_PAGE = 67, 69, 84
MACRO_ROWS = 6
JOURNAL_ROWS = 6
MESSAGE_MAX = 300  # символов текста ошибки на странице error
ICON_JOURNAL, ICON_WARNING = 267, 249  # значки строки состояния главной
PROMPT = "// action:prompt_"
BUTTON_COLORS = {"primary": BLUE, "error": RED, "warning": AMBER}

# Подсказки к известным ошибкам: подстрока -> текст; порядок важен
HINTS = (
    ("not heating at expected rate", "check heater and thermistor"),
    ("ADC out of range", "check thermistor wiring"),
    ("Probe triggered prior to movement", "check the probe and its wiring"),
    ("No trigger on probe", "check the probe and its wiring"),
    # E-stop с экрана и M112: дальше только FIRMWARE_RESTART
    ("Shutdown due to webhooks request", "E-stop: press Firmware restart"),
    ("Shutdown due to M112 command", "E-stop: press Firmware restart"),
)
# Ошибки G-кода, после которых Klipper остаётся ready
GCODE_ERRORS = ("No trigger on", "Probe triggered prior to movement")


def hint_for(message: str) -> str:
    for needle, hint in HINTS:
        if needle in message:
            return hint
    if "No trigger on " in message:  # No trigger on x after full movement
        axis = message.split("No trigger on ", 1)[1].split(maxsplit=1)[0]
        return f"check {axis.upper()} endstop"
    return ""


def clean(text: str) -> str:
    return text.replace('"', "'").replace("\r", "").replace("\n", "\\r")


class Messages(Dialog):
    journal_top = 0
    unread = False
    error_text = ""
    error_restart = True  # shutdown: кнопки перезапуска; ошибка G-кода: только OK
    prompt: dict | None = None  # собираемый action:prompt

    macro_back = "main"  # откуда открыт список макросов
    macro_top = 0  # первая показанная строка списка макросов

    def page_keys(self) -> dict[int, Handler]:
        return {
            JOURNAL_PAGE: self.on_journal,
            ERROR_PAGE: self.on_error,
            MACRO_PAGE: self.on_macro,
        }

    def pages(self) -> dict:
        return {
            JOURNAL_PAGE: self.show_journal,
            ERROR_PAGE: self.show_error,
            MACRO_PAGE: self.show_macros,
        }

    # Журнал

    def journal_add(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.journal.appendleft((self.now().strftime("%H:%M"), text))
        self.unread = True

    def journal_icon(self) -> int:
        return ICON_WARNING if self.unread or self.warnings else ICON_JOURNAL

    def show_journal(self) -> None:
        if self.page_fresh:
            self.unread, self.alert = False, ""
        entries = list(self.journal)
        self.journal_top = min(
            self.journal_top, max(len(entries) - 1, 0) // JOURNAL_ROWS * JOURNAL_ROWS
        )
        for i in range(JOURNAL_ROWS):
            n = self.journal_top + i
            if n < len(entries):
                time, text = entries[n]
                line = f"{time} {text}"
            else:
                line = "No messages" if not entries and i == 0 else ""
            self.send(f'journal.e{i + 1}.txt="{clean(line)[:MESSAGE_MAX]}"')
        pages = (len(entries) + JOURNAL_ROWS - 1) // JOURNAL_ROWS
        self.send(
            f'journal.tpage.txt="{self.journal_top // JOURNAL_ROWS + 1}/{pages}"'
            if pages
            else 'journal.tpage.txt=""'
        )

    def on_journal(self, value: int) -> bool:
        if value == 0:
            self.send("page main")
        elif value == 7:
            self.journal_top = max(self.journal_top - JOURNAL_ROWS, 0)
            self.show_journal()
        elif value == 8:
            if self.journal_top + JOURNAL_ROWS < len(self.journal):
                self.journal_top += JOURNAL_ROWS
            self.show_journal()
        else:
            return False
        return True

    def on_status(self, changed: dict[str, dict]) -> None:
        super().on_status(changed)
        message = changed.get("display_status", {}).get("message")
        if message:
            self.journal_add(message)  # M117
        if "configfile" in changed:
            self.check_warnings()

    def check_warnings(self) -> None:
        """Предупреждения конфига Klipper: записи журнала, значок пока они есть."""
        found = [
            w.get("message", "") for w in self.get("configfile", "warnings", []) or []
        ]
        for text in found:
            if text and text not in self.warnings:
                self.journal_add(f"Klipper: {text}")
        self.warnings = {t for t in found if t} | self.moonraker_warnings

    async def fetch_moonraker_warnings(self) -> None:
        if self.moonraker is None:
            return
        try:
            info = await self.moonraker.server_info()
        except MoonrakerError as e:
            log.info("server info: %s", e)
            return
        for text in info.get("warnings", []):
            if text not in self.moonraker_warnings:
                self.journal_add(f"Moonraker: {text}")
                self.moonraker_warnings.add(text)
        self.warnings |= self.moonraker_warnings

    # Страница error

    def show_shutdown(self, message: str) -> None:
        """Klipper ушёл в shutdown/error: страница error с перезапусками."""
        self.journal_add(
            f"Klipper {self.get('webhooks', 'state', 'shutdown')}: {message}"
        )
        self.open_error(message, restart=True)

    def open_error(self, message: str, restart: bool) -> None:
        self.error_text, self.error_restart = message, restart
        self.send("page error")

    def show_error(self) -> None:
        title = "Klipper shutdown" if self.error_restart else "Error"
        self.send(f'error.ttitle.txt="{title}"')
        self.send(f'error.tmsg.txt="{clean(self.error_text)[:MESSAGE_MAX]}"')
        self.send(f'error.thint.txt="{hint_for(self.error_text)}"')
        for name in ("b1", "b2"):
            self.send(f"vis {name},{int(self.error_restart)}")
        # Reboot host умеет только Moonraker
        self.send(f"vis b3,{int(self.error_restart and self.moonraker is not None)}")
        self.send(f"vis b4,{int(not self.error_restart)}")

    def on_webhook_error(self, method: str, error: str) -> None:
        self.journal_add(f"{method} failed: {error}")

    def on_gcode_error(self, error: str) -> None:
        super().on_gcode_error(error)
        if any(needle in error for needle in GCODE_ERRORS):
            self.open_error(error, restart=False)

    def reboot_host(self) -> None:
        if self.moonraker is not None:
            moonraker = self.moonraker

            async def reboot() -> None:
                try:
                    await moonraker.reboot()
                except MoonrakerError as e:
                    log.warning("reboot: %s", e)

            self.spawn(reboot())

    def on_error(self, value: int) -> bool:
        if value == 1:
            self.webhook("gcode/restart")
        elif value == 2:
            self.webhook("gcode/firmware_restart")
        elif value == 3:
            self.ask(
                "Reboot host?",
                "The printer host restarts; the screen reconnects in a minute.",
                [Button("Reboot", RED, self.reboot_host), Button("Cancel")],
            )
        elif value == 4:
            self.send("page main")
        else:
            return False
        return True

    def emergency_stop(self) -> None:
        self.ask(
            "Emergency stop?",
            "Motors and heaters stop at once. To go on, press Firmware restart.",
            [Button("E-stop", RED, self.do_emergency_stop), Button("Cancel")],
        )

    def do_emergency_stop(self) -> None:
        # страницу error откроет уход webhooks.state в shutdown, а не сама кнопка
        self.webhook("emergency_stop")

    # Список макросов (страница macro)

    def set_macros(self, objects: list[str]) -> None:
        """Имена из objects/list: `gcode_macro <имя>`, служебные `_…` скрыты."""
        names = [o.split(" ", 1)[1] for o in objects if o.startswith("gcode_macro ")]
        self.all_macros = set(names)
        self.macros = [n for n in names if not n.startswith("_")]

    def open_macros(self, back: str) -> None:
        self.macro_back, self.macro_top = back, 0
        self.send("page macro")

    def show_macros(self) -> None:
        if self.page_fresh:  # список меняется только листанием
            self.render_macros()

    def render_macros(self) -> None:
        """Строки страницы macro: по MACRO_ROWS, с номером страницы."""
        shown = self.macros[self.macro_top : self.macro_top + MACRO_ROWS]
        for i in range(MACRO_ROWS):
            name = f"  {shown[i]}" if i < len(shown) else ""
            self.send(f'macro.tn{i}.txt="{name}"')
        pages = max(page_count(len(self.macros), MACRO_ROWS), 1)
        self.send(f'macro.tpage.txt="{self.macro_top // MACRO_ROWS + 1}/{pages}"')

    def on_macro(self, value: int) -> bool:
        """0 назад, 1..6 строка (подтверждение и запуск), 7/8 листание."""
        if value == 0:
            self.send(f"page {self.macro_back}")
        elif 1 <= value <= MACRO_ROWS:
            n = self.macro_top + value - 1
            if n < len(self.macros):
                name = self.macros[n]
                self.ask(
                    f"Run {name}?",
                    "The macro runs in Klipper right away.",
                    [Button("Run", BLUE, lambda: self.gcode(name)), Button("Cancel")],
                )
        elif value in (7, 8):
            top = scroll(self.macro_top, len(self.macros), MACRO_ROWS, value == 8)
            if top != self.macro_top:
                self.macro_top = top
                self.render_macros()
        else:
            return False
        return True

    def on_console(self, event: Console) -> None:
        """Текст с экрана: только номер слоя с kbd_num, ввода G-кода нет."""
        if event.addr == KEY_NUMBER:
            self.on_number(event.text)
            return
        log.info("unsupported console addr=0x%04X %r", event.addr, event.text)

    # Вывод G-кода: RESPOND, ошибки и action:prompt

    def on_gcode_output(self, response: str) -> None:
        """Ответ Klipper из gcode/subscribe_output, включая ошибки (`!! …`)."""
        if not self.booted or ("B:" in response and "T0:" in response):
            return
        for line in response.splitlines():
            if line.startswith(PROMPT):
                self.on_prompt(line[len(PROMPT) :])
            elif line.startswith("!! "):
                self.journal_add(line[3:])
                self.alert = line[3:]
            elif line.startswith(("echo: ", "// ")):
                self.journal_add(line.split(" ", 1)[1])

    def on_prompt(self, line: str) -> None:
        command, _, arg = line.partition(" ")
        if command == "begin":
            self.prompt = {"title": arg, "text": [], "buttons": []}
        elif self.prompt is None:
            if command == "end" and self.page == DIALOG_PAGE:
                self.close_dialog()
        elif command == "text":
            self.prompt["text"].append(arg)
        elif command in ("button", "footer_button"):
            label, gcode, style = ([*arg.split("|"), "", ""])[:3]
            self.prompt["buttons"].append((label, gcode or label, style))
        elif command == "show":
            self.show_prompt(self.prompt)
        elif command == "end":
            self.prompt = None
            if self.page == DIALOG_PAGE:
                self.close_dialog()

    def show_prompt(self, prompt: dict) -> None:
        buttons = prompt["buttons"]
        if len(buttons) > 3:
            self.journal_add(
                f"Prompt '{prompt['title']}': {len(buttons)} buttons, showing 3"
            )
        self.ask(
            prompt["title"],
            " ".join(prompt["text"]),
            [
                Button(
                    label, BUTTON_COLORS.get(style, TILE), lambda g=gcode: self.gcode(g)
                )
                for label, gcode, style in buttons[:3]
            ]
            or [Button("OK")],
        )
