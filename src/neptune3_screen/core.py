"""Ядро экрана: состояние, отправка команд, статус Klipper, G-код и диспетчер нажатий.

Разделы (printing, prepare, messages, settings) — миксины над `Core`: каждый
объявляет свои адреса в `register()`, `Screen` собирает их вместе.
"""

import asyncio
import logging
import os
import time
import tomllib
from collections import deque
from collections.abc import Callable, Coroutine
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .config import Config
from .gcodemeta import read_metadata
from .moonraker import Moonraker
from .protocol import Touch

log = logging.getLogger(__name__)

ACTIVE_PRINT = ("printing", "paused")
NAME_MAX = 39
# PLA, ABS, PETG, TPU и LEVEL (прогрев перед калибровкой): (сопло, стол)
DEFAULT_PRESETS = ((200, 60), (240, 80), (220, 60), (200, 50), (140, 60))
DEFAULT_GCODES = Path("~/printer_data/gcodes").expanduser()
NOZZLE, BED = "extruder", "heater_bed"

KEY_HARDWARE_TEST = 0x2202
KEY_FIRMWARE = 0x4202  # своя прошивка n3s: страница boot шлёт версию интерфейса
KEY_PAGE = 0x4203  # страница n3s-3 при показе шлёт свой номер
KEY_NUMBER = 0x4204  # слой паузы с kbd_num: текстовый кадр 42
# Нужная прошивка экрана и её рукопожатие 0x4202: n3s-4 шлёт 3, n3s-3 — 2,
# n3s-1/2 — 1, сток — ничего. С меньшим интерфейсом сервис не работает.
FIRMWARE, INTERFACE = "n3s-4", 3
JOURNAL_SIZE = 30
# Адреса нескольких страниц: нажатие разбирает раздел показанной страницы (page_keys)
SHARED_KEYS = (0x5006, 0x5007, 0x5008)

GcodeDone = Callable[[str | None], None]
Handler = Callable[[int], bool | None]


def rgb565(r: int, g: int, b: int) -> int:
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


# Цвета n3s-3 (design: «Стиль без фоновых картинок»)
TILE = rgb565(40, 46, 56)
TEXT = rgb565(230, 233, 238)
GREEN = rgb565(46, 160, 67)
AMBER = rgb565(240, 160, 32)
BLUE = rgb565(47, 129, 247)
RED = rgb565(220, 53, 69)
CAPTION = rgb565(150, 158, 170)
DIM = rgb565(90, 96, 106)  # недоступная кнопка


def truncate(text: str, limit: int) -> str:
    """Текст в поле экрана: длинный обрезается с `..`."""
    return text if len(text) <= limit else text[: limit - 2] + ".."


def display_name(filename: str) -> str:
    name = os.path.splitext(os.path.basename(filename))[0].replace('"', "'")
    return truncate(name, NAME_MAX)


def page_count(total: int, rows: int) -> int:
    """Число страниц списка по rows строк."""
    return (total + rows - 1) // rows


def scroll(top: int, total: int, rows: int, down: bool) -> int:
    """Первая строка после листания; на краю списка остаётся прежней."""
    if down:
        return top + rows if top + rows < total else top
    return max(top - rows, 0)


def service_version() -> str:
    try:
        return version("neptune3-screen")
    except PackageNotFoundError:  # запуск из checkout через PYTHONPATH, как на принтере
        try:
            with open(Path(__file__).parents[2] / "pyproject.toml", "rb") as f:
                return tomllib.load(f)["project"]["version"]
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            return "dev"


def swap_bytes(value: int) -> int:
    """Ввод с клавиатуры экрана приходит с переставленными байтами."""
    return int.from_bytes(value.to_bytes(2, "little"), "big")


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(value, hi))


class Core:
    def __init__(
        self,
        send: Callable[[str], None],
        gcode: Callable[[str, GcodeDone], None],
        spawn: Callable[[Coroutine], None] | None = None,
        boot_step_delay: float = 0.03,
        refresh_interval: float = 2.0,
        preview_delay: float = 0.2,
        presets: tuple[tuple[int, int], ...] = DEFAULT_PRESETS,
        gcodes_dir: Path = DEFAULT_GCODES,
        state_path: Path | None = None,
        light: str = "LED_Light",
        filament_sensor: str = "filament_sensor",
        config: Config | None = None,
        moonraker: Moonraker | None = None,
        webhook: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config or Config()
        self.moonraker = moonraker
        # методы API-сокета Klipper: gcode/restart, gcode/firmware_restart, emergency_stop
        if webhook is None:
            webhook = lambda method: log.warning("no webhook %s", method)
        self.webhook = webhook
        self.klipper_version = ""
        self.clock: Callable[[], float] = time.monotonic  # подменяют тесты
        self.now: Callable[[], datetime] = datetime.now
        self._send = send
        self._gcode = gcode
        self.spawn = spawn or (
            lambda coro: asyncio.get_running_loop().create_task(coro)
        )
        self.boot_step_delay = boot_step_delay
        self.refresh_interval = refresh_interval
        self.preview_delay = preview_delay
        self.default_presets = [list(p) for p in presets]
        self.presets = [list(p) for p in presets]
        self.gcodes_dir = gcodes_dir
        self.state_path = state_path
        self.light = f"led {light}"
        self.light_name = light
        self.sensor = f"filament_switch_sensor {filament_sensor}"
        self.sensor_name = filament_sensor
        self.max_temp = {NOZZLE: float("inf"), BED: float("inf")}
        self.min_extrude_temp = 170.0
        self.bed_screws: list[
            str
        ] = []  # имена винтов [bed_screws] для ручной регулировки
        self.has_screws_tilt = False
        self.status: dict[str, dict] = {}
        self.booted = False
        self.interface = 0  # из рукопожатия 0x4202
        self.blocked = False  # загрузка кончилась без нужной прошивки, ждём рукопожатия
        self.page: int | None = None  # номер показанной страницы n3s-3
        self.page_fresh = False
        self.macros: list[str] = []  # без служебных `_…`
        self.all_macros: set[str] = set()
        self.selected: str | None = None
        self.unit = 10  # шаг температуры
        self.preset_select = 0
        self.axis_step = 1.0
        self.print_meta: dict = {}  # метаданные печатаемого файла (gcodemeta)
        self.history: list[dict] = []  # последние печати, новые первыми
        # кэш метаданных файлов: имя -> (mtime, метаданные); read_metadata подменяют тесты
        self.file_meta: dict[str, tuple[int | None, dict]] = {}
        self.read_metadata: Callable[[Path], dict] = read_metadata
        self.layer = 0  # принятый номер слоя текущей печати
        self.layer_seen: tuple[int, float] | None = None  # больший слой и когда впервые
        self.pause_layer = 0  # пауза на этом слое; 0 — не задана
        self.tune_select = "nozzle"  # величина на странице tune
        self.pid_targets: dict[str, int] = {}  # температура PID по нагревателю
        self.alert = (
            ""  # RESPOND TYPE=error: красным в строке состояния до открытия журнала
        )
        self.journal: deque[tuple[str, str]] = deque(
            maxlen=JOURNAL_SIZE
        )  # (HH:MM, текст)
        self.warnings: set[str] = (
            set()
        )  # предупреждения Klipper и Moonraker, пока они есть
        self.moonraker_warnings: set[str] = set()
        self.preview_path: Path | None = None  # чья миниатюра лежит в printpause.va1
        self.preview_ok = False
        self.preview_lock = asyncio.Lock()

    def send(self, command: str) -> None:
        if command.startswith("page "):
            log.info("screen %s", command)
        self._send(command)

    # Статус Klipper

    def get(self, obj: str, field: str, default=0.0):
        return self.status.get(obj, {}).get(field, default)

    def print_state(self) -> str:
        return self.get("print_stats", "state", "standby")

    def target(self, heater: str) -> int:
        return int(self.get(heater, "target"))

    def temperature(self, heater: str) -> int:
        return int(self.get(heater, "temperature"))

    def sensor_enabled(self) -> bool:
        return bool(self.get(self.sensor, "enabled", False))

    def filament_present(self) -> bool:
        if self.sensor not in self.status or not self.sensor_enabled():
            return True
        return bool(self.get(self.sensor, "filament_detected", True))

    def set_settings(self, settings: dict[str, dict]) -> None:
        """Пределы нагревателей и винты стола из configfile.settings."""
        self.max_temp = {h: float(settings[h]["max_temp"]) for h in (NOZZLE, BED)}
        self.min_extrude_temp = float(settings[NOZZLE].get("min_extrude_temp", 170.0))
        screws = settings.get("bed_screws", {})
        self.bed_screws = [
            screws.get(f"screw{i}_name", f"screw at {screws[f'screw{i}']}")
            for i in range(1, 10)
            if f"screw{i}" in screws
        ]
        self.has_screws_tilt = "screws_tilt_adjust" in settings

    def update_status(self, status: dict[str, dict]) -> None:
        old_state = self.print_state()
        for name, fields in status.items():
            self.status.setdefault(name, {}).update(fields)
        if not self.booted:
            return
        state = self.print_state()
        if state != old_state:
            self.on_print_state(old_state, state)
        self.on_status(status)

    def on_print_state(self, old: str, new: str) -> None:
        """Смена состояния печати; разделы переопределяют."""

    def on_status(self, changed: dict[str, dict]) -> None:
        """Изменившиеся поля статуса Klipper; разделы переопределяют."""

    def on_number(self, text: str) -> None:
        """Число, набранное на kbd_num; разделы переопределяют."""
        log.info("unexpected number %r", text)

    # Действия Klipper. Статус обновляется сразу, не дожидаясь подписки,
    # чтобы следующие нажатия считались от нового значения.

    def gcode(self, script: str, then: Callable[[], None] | None = None) -> None:
        def done(error: str | None) -> None:
            if error is not None:
                self.on_gcode_error(error)
            elif then:
                then()

        self._gcode(script, done)

    def on_gcode_error(self, error: str) -> None:
        """G-код вернул ошибку; разделы переопределяют (журнал, страница error)."""

    def on_webhook_error(self, method: str, error: str) -> None:
        """Klipper отказал в методе (E-stop, перезапуск); делает Messages."""

    def emergency_stop(self) -> None:
        """E-stop с подтверждением; делает Messages."""

    def save_state(self) -> None:
        """Пресеты и история печатей в файл состояния; делает Prepare."""

    def open_macros(self, back: str) -> None:
        """Список макросов с возвратом на back; делает Messages."""

    def journal_icon(self) -> int:
        """Значок журнала в строке состояния главной; делает Messages."""
        return 267

    def homed(self) -> bool:
        return "xyz" in self.get("toolhead", "homed_axes", "")

    def home_first(self) -> str:
        """`G28\\n`, если оси не в home: префикс для перемещений (позиции);
        калибровки, опускающие сопло к столу, делают G28 всегда (homed_script)."""
        return "" if self.homed() else "G28\n"

    def set_target(self, heater: str, value: float) -> None:
        value = int(clamp(value, 0, self.max_temp[heater]))
        self.gcode(f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={value}")
        self.status.setdefault(heater, {})["target"] = value

    def set_fan(self, value: int) -> None:
        self.gcode(f"M106 S{value}" if value else "M107")
        self.status.setdefault("fan", {})["speed"] = value / 255

    # Нажатия

    def on_touch(self, touch: Touch) -> None:
        addr, value = touch
        if self.interface < INTERFACE and addr != KEY_FIRMWARE:
            log.info(
                "touch addr=0x%04X ignored: screen firmware %s required", addr, FIRMWARE
            )
            return
        handler = self.handlers().get(addr)
        if handler is None or handler(value) is False:
            log.info("unsupported touch addr=0x%04X value=0x%X", addr, value)

    def _collect(self, method: str) -> dict:
        """Словари `method()` каждого класса в MRO, база первой."""
        table: dict = {}
        for cls in reversed(type(self).__mro__):
            collect = cls.__dict__.get(method)
            if collect is not None:
                table.update(collect(self))
        return table

    def handlers(self) -> dict[int, Handler]:
        """Адреса нажатий всех разделов (`register()`)."""
        return self._collect("register")

    def page_views(self) -> dict[int, Callable[[], None]]:
        """Номер страницы n3s-3 -> функция, заполняющая её поля (`pages()`)."""
        return self._collect("pages")

    def page_handlers(self) -> dict[int, Handler]:
        """Номер страницы -> обработчик общего адреса (`page_keys()`)."""
        return self._collect("page_keys")

    def on_shared(self, value: int) -> bool:
        handler = self.page_handlers().get(self.page) if self.page is not None else None
        return handler is not None and handler(value) is not False

    def show_page(self) -> None:
        """Поля показанной страницы; другим страницам ничего не шлём."""
        view = self.page_views().get(self.page) if self.page is not None else None
        if view:
            view()

    def register(self) -> dict[int, Handler]:
        return {
            KEY_HARDWARE_TEST: lambda v: v == 0x0F,  # предложение теста, игнорируем
            KEY_FIRMWARE: self.on_firmware,
            KEY_PAGE: self.on_page,
            **dict.fromkeys(SHARED_KEYS, self.on_shared),
        }

    def on_firmware(self, value: int) -> bool:
        if value < 1:
            return False
        self.interface = value
        log.info("screen firmware n3s, interface %d", value)
        if self.blocked and value >= INTERFACE:
            self.blocked = False
            self.finish_boot()
        return True

    def finish_boot(self) -> None:
        """Конец загрузки после рукопожатия n3s-3; Screen переопределяет."""

    def on_page(self, value: int) -> None:
        self.page = value
        self.page_fresh = True  # страница только что показана: поля сразу, без пауз
        try:
            self.show_page()
        finally:
            self.page_fresh = False

    # Подсветка: главная и страница печати

    def light_on(self) -> bool:
        data = self.get(self.light, "color_data", [])
        return any(v > 0 for color in data for v in color)

    def toggle_light(self) -> None:
        level = int(not self.light_on())
        self.gcode(
            f"SET_LED LED={self.light_name} RED={level} GREEN={level} "
            # SYNC=0: не ждать очереди движений, иначе свет переключается с задержкой
            f"BLUE={level} WHITE={level} SYNC=0"
        )
        self.status.setdefault(self.light, {})["color_data"] = [[level] * 4]
