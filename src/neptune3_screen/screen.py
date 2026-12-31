"""Логика экрана: на вход статус Klipper и нажатия, на выход команды экрану и G-коды.

Адреса кнопок и страницы стоковой прошивки экрана взяты из Marlin
`extui/elegoo_neptune_3/neptune3_tft.cpp`.
"""

import asyncio
import json
import logging
import os
import tomllib
from collections.abc import Callable, Coroutine
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .files import read_preview
from .protocol import Console, Touch
from .thumbs import thumbnail

log = logging.getLogger(__name__)

ACTIVE_PRINT = ("printing", "paused")
NAME_MAX = 39
# PLA, ABS, PETG, TPU и LEVEL (прогрев перед калибровкой): (сопло, стол)
DEFAULT_PRESETS = ((200, 60), (240, 80), (220, 60), (200, 50), (140, 60))
LEVEL_PRESET = 4
DEFAULT_GCODES = Path("~/printer_data/gcodes").expanduser()
NOZZLE, BED = "extruder", "heater_bed"
UNIT_STEPS = {5: 1, 6: 5, 7: 10}
AXIS_STEPS = {1: 0.1, 2: 1.0, 3: 10.0}
AXIS_FEED = {"X": 3000, "Y": 3000, "Z": 600}
THUMB_BACKGROUND = (24, 28, 37)  # плитка превью
PREVIEW_SIZE, PREVIEW_COLORS = 160, 1024
TEXT_CHUNK = 512  # символов ColPic в одной команде, как у KlipperLCD

KEY_STOP_PRINT = 0x1008
KEY_PAUSE_PRINT = 0x100A
KEY_RESUME_PRINT = 0x100C
KEY_TEMP_SCREEN = 0x1030
KEY_COOL_SCREEN = 0x1032
KEY_HOTEND_TEMP = 0x1034
KEY_BED_TEMP = 0x103A
KEY_SETTINGS = 0x103E
KEY_SETTINGS_BACK = 0x1040
KEY_BED_LEVEL = 0x1044
KEY_AXIS_PAGE = 0x1046
KEY_X_MOVE = 0x1048
KEY_Y_MOVE = 0x104A
KEY_Z_MOVE = 0x104C
KEY_FILAMENT_CHECK = 0x105E
KEY_STORE_MEMORY = 0x1098
KEY_PRINT_FILE = 0x2198
KEY_PRESET_NOZZLE = 0x2200
KEY_PRESET_BED = 0x2201
KEY_HARDWARE_TEST = 0x2202
KEY_CONSOLE = 0x4201  # прошивка KlipperLCD: текст консоли и кнопка «назад»
KEY_FIRMWARE = 0x4202  # своя прошивка n3s: страница boot шлёт версию интерфейса

# Подстрока ошибки Klipper -> страница экрана; порядок важен
SHUTDOWN_PAGES = (
    ("extruder not heating", "err_nozzleheat"),
    ("heater_bed not heating", "err_bedheat"),
    ("ADC out of range", "err_heatfail"),
)
GCODE_ERROR_PAGES = (
    ("Probe triggered prior to movement", "err_probefail"),
    ("No trigger on probe", "err_probefail"),
    ("No trigger on", "err_homefail"),
)

GcodeDone = Callable[[str | None], None]


def display_name(filename: str) -> str:
    name = os.path.splitext(os.path.basename(filename))[0].replace('"', "'")
    return name if len(name) <= NAME_MAX else name[: NAME_MAX - 2] + ".."


def service_version() -> str:
    try:
        return version("neptune3-screen")
    except PackageNotFoundError:  # запуск из checkout через PYTHONPATH, как на принтере
        try:
            with open(Path(__file__).parents[2] / "pyproject.toml", "rb") as f:
                return tomllib.load(f)["project"]["version"]
        except (OSError, KeyError, tomllib.TOMLDecodeError):
            return "dev"


def print_time(seconds: float) -> str:
    minutes = int(seconds) // 60
    return f"{minutes // 60} h {minutes % 60} min"


def swap_bytes(value: int) -> int:
    """Ввод с клавиатуры экрана приходит с переставленными байтами."""
    return int.from_bytes(value.to_bytes(2, "little"), "big")


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(value, hi))


def png_colpic(path: Path, size: int, colors: int) -> str | None:
    """ColPic из PNG-миниатюры Orca; кэш по mtime, считать в потоке."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    return thumbnail(path, mtime, size, THUMB_BACKGROUND, colors)


class Screen:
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
    ) -> None:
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
        self.status: dict[str, dict] = {}
        self.booted = False
        self.macros: list[str] = []
        self.selected: str | None = None
        self.unit = 10  # шаг температуры
        self.preset_select = 0
        self.axis_step = 1.0
        self.own_firmware = False
        self.preview_path: Path | None = None  # чья миниатюра лежит в printpause.va1
        self.preview_ok = False
        self.preview_lock = asyncio.Lock()
        self.load_state()

    def send(self, command: str) -> None:
        if command.startswith("page "):
            log.info("screen %s", command)
        self._send(command)

    # Статус Klipper

    def get(self, obj: str, field: str, default=0.0):
        return self.status.get(obj, {}).get(field, default)

    def print_state(self) -> str:
        return self.get("print_stats", "state", "standby")

    def progress(self) -> int:
        return int(self.get("virtual_sdcard", "progress") * 100)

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

    def update_status(self, status: dict[str, dict]) -> None:
        old_state = self.print_state()
        for name, fields in status.items():
            self.status.setdefault(name, {}).update(fields)
        if not self.booted:
            return
        state = self.print_state()
        if state != old_state:
            self.on_print_state(old_state, state)

    def on_print_state(self, old: str, new: str) -> None:
        if new == "printing" and old != "paused":
            self.show_print_start()
        elif new == "paused":
            self.send("page printpause")
        elif new == "complete":
            self.send("printpause.printprocess.val=100")
            self.send('printpause.printvalue.txt="100"')
            self.send("page printfinish")
        elif new in ("cancelled", "error"):
            self.send("page main")

    def show_shutdown(self, message: str) -> None:
        """Klipper ушёл в shutdown/error: страница ошибки, если есть подходящая."""
        for needle, page in SHUTDOWN_PAGES:
            if needle in message:
                self.send(f"page {page}")
                return

    # Что показывает экран

    def show_print_start(self) -> None:
        name = display_name(self.get("print_stats", "filename", ""))
        self.send(f'printpause.t0.txt="{name}"')
        self.send("restFlag1=0")
        self.send("restFlag2=1")
        self.send("dim=multiset.h0.val")
        self.send("page printpause")

    def show_pretemps(self, nozzle: bool = True, bed: bool = True) -> None:
        for obj, field, shown in (
            (NOZZLE, "nozzletemp", nozzle),
            (BED, "bedtemp", bed),
        ):
            if shown:
                self.send(
                    f'pretemp.{field}.txt="{self.temperature(obj)} / {self.target(obj)}"'
                )

    def show_print_data(self) -> None:
        speed = round(self.get("gcode_move", "speed_factor", 1.0) * 100)
        fan = round(self.get("fan", "speed") * 255)
        z = self.get("gcode_move", "gcode_position", [0.0, 0.0, 0.0])[2]
        self.send(f'printpause.printspeed.txt="{speed}"')
        self.send(f'printpause.fanspeed.txt="{fan}"')
        self.send(f"printpause.zvalue.val={round(z * 10)}")
        duration = self.get("print_stats", "print_duration")
        self.send(f'printpause.printtime.txt="{print_time(duration)}"')
        self.show_progress()

    def show_progress(self) -> None:
        self.send(f"printpause.printprocess.val={self.progress()}")
        self.send(f'printpause.printvalue.txt="{self.progress()}"')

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

    def show_preset(self) -> None:
        nozzle, bed = self.presets[self.preset_select]
        self.send(f"tempsetvalue.nozzletemp.val={nozzle}")
        self.send(f"tempsetvalue.bedtemp.val={bed}")

    def refresh(self) -> None:
        if self.sensor in self.status:
            self.send(f"set.va1.val={int(self.sensor_enabled())}")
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

    async def send_text(self, var: str, text: str) -> None:
        """Длинная строка кусками с паузой: буфер UART экрана маленький."""
        self.send(f'{var}=""')
        for i in range(0, len(text), TEXT_CHUNK):
            self.send(f'{var}+="{text[i : i + TEXT_CHUNK]}"')
            await asyncio.sleep(self.preview_delay)

    def show_picture(self, cp: str, var: str, shown: bool) -> None:
        """Нарисовать ColPic из var в буфере cp или спрятать буфер; без close() write рисует мусор."""
        self.send(f"{cp}.close()")
        if shown:
            self.send(f"{cp}.aph=127")
            self.send(f"{cp}.write({var})")
        else:
            self.send(f"{cp}.aph=0")

    async def load_preview(self, path: Path) -> bool:
        """Миниатюра файла в глобальной printpause.va1: `;simage:` или PNG Orca. Повторно не шлёт."""
        async with self.preview_lock:
            if path != self.preview_path:
                text = "".join(read_preview(path)) or await asyncio.to_thread(
                    png_colpic, path, PREVIEW_SIZE, PREVIEW_COLORS
                )
                self.preview_path = None
                await self.send_text("printpause.va1.txt", text or "")
                self.preview_path, self.preview_ok = path, bool(text)
            return self.preview_ok

    async def preview(self, path: Path) -> None:
        shown = await self.load_preview(path)
        self.show_picture("printpause.cp0", "printpause.va1.txt", shown)

    async def askprint_preview(self, path: Path) -> None:
        shown = await self.load_preview(path)
        self.show_picture("askprint.cp0", "printpause.va1.txt", shown)

    # Действия Klipper. Статус обновляется сразу, не дожидаясь подписки,
    # чтобы следующие нажатия считались от нового значения.

    def gcode(self, script: str, then: Callable[[], None] | None = None) -> None:
        def done(error: str | None) -> None:
            if error is None:
                if then:
                    then()
                return
            for needle, page in GCODE_ERROR_PAGES:
                if needle in error:
                    self.send(f"page {page}")
                    return

        self._gcode(script, done)

    def set_target(self, heater: str, value: float) -> None:
        value = int(clamp(value, 0, self.max_temp[heater]))
        self.gcode(f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={value}")
        self.status.setdefault(heater, {})["target"] = value

    def set_fan(self, value: int) -> None:
        self.gcode(f"M106 S{value}" if value else "M107")
        self.status.setdefault("fan", {})["speed"] = value / 255

    def move_axis(self, index: int, positive: bool) -> None:
        axis = "XYZ"[index]
        position = list(self.get("toolhead", "position", [0.0, 0.0, 0.0, 0.0]))
        lo = self.get("toolhead", "axis_minimum", [0.0] * 4)[index]
        hi = self.get("toolhead", "axis_maximum", [0.0] * 4)[index]
        step = self.axis_step if positive else -self.axis_step
        delta = round(clamp(position[index] + step, lo, hi) - position[index], 3)
        if not delta:
            return
        self.gcode(f"G91\nG1 {axis}{delta:g} F{AXIS_FEED[axis]}\nG90")
        position[index] += delta
        self.status.setdefault("toolhead", {})["position"] = position

    def start_print(self, filename: str) -> None:
        if not self.filament_present():
            self.send("page nofilament")
            return
        name = display_name(filename)
        self.send(f'printpause.t0.txt="{name}"')
        self.send('printpause.printvalue.txt="0"')
        self.send("printpause.printprocess.val=0")
        self.send("page printpause")
        self.send("restFlag2=0")
        self.gcode("M220 S100")
        self.gcode(f'SDCARD_PRINT_FILE FILENAME="{filename}"')
        self.spawn(self.preview(self.gcodes_dir / filename))

    def cancel(self) -> None:
        self.send("page wait")
        self.gcode("CANCEL_PRINT")

    def set_settings(self, settings: dict[str, dict]) -> None:
        """Пределы нагревателей из configfile.settings."""
        self.max_temp = {h: float(settings[h]["max_temp"]) for h in (NOZZLE, BED)}

    # Пресеты

    def load_state(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            saved = json.loads(self.state_path.read_text())["presets"]
            # Файл мог быть записан версией с меньшим числом пресетов
            for i, (nozzle, bed) in enumerate(saved[: len(self.presets)]):
                self.presets[i] = [int(nozzle), int(bed)]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("cannot read %s: %s", self.state_path, e)

    def save_state(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.write_text(json.dumps({"presets": self.presets}))
        except OSError as e:
            log.warning("cannot write %s: %s", self.state_path, e)

    # Консоль и макросы (прошивка KlipperLCD)

    def set_macros(self, objects: list[str]) -> None:
        """Имена из objects/list: `gcode_macro <имя>`, служебные `_…` скрыты."""
        names = (o.split(" ", 1)[1] for o in objects if o.startswith("gcode_macro "))
        self.macros = [n for n in names if not n.startswith("_")]

    def on_console(self, event: Console) -> None:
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

    # Нажатия

    def on_touch(self, touch: Touch) -> None:
        addr, value = touch
        handler = self.handlers().get(addr)
        if handler is None or handler(value) is False:
            log.info("unsupported touch addr=0x%04X value=0x%X", addr, value)

    def handlers(self) -> dict[int, Callable[[int], bool | None]]:
        return {
            KEY_STOP_PRINT: self.on_stop,
            KEY_PAUSE_PRINT: self.on_pause,
            KEY_RESUME_PRINT: self.on_resume,
            KEY_TEMP_SCREEN: self.on_temp_screen,
            KEY_COOL_SCREEN: self.on_cool_screen,
            KEY_HOTEND_TEMP: lambda v: self.on_typed_temp(NOZZLE, v),
            KEY_BED_TEMP: lambda v: self.on_typed_temp(BED, v),
            KEY_SETTINGS: self.on_settings,
            KEY_SETTINGS_BACK: self.on_settings_back,
            KEY_BED_LEVEL: self.on_bed_level,
            KEY_AXIS_PAGE: self.on_axis_page,
            KEY_X_MOVE: lambda v: self.move_axis(0, v == 1),
            KEY_Y_MOVE: lambda v: self.move_axis(1, v == 1),
            KEY_Z_MOVE: lambda v: self.move_axis(2, v == 1),
            KEY_FILAMENT_CHECK: self.on_filament_check,
            KEY_STORE_MEMORY: self.on_store_memory,
            KEY_PRINT_FILE: self.on_print_file,
            KEY_PRESET_NOZZLE: lambda v: self.on_preset_edit(0, v),
            KEY_PRESET_BED: lambda v: self.on_preset_edit(1, v),
            KEY_HARDWARE_TEST: lambda v: v == 0x0F,  # предложение теста, игнорируем
            KEY_CONSOLE: self.on_console_back,
            KEY_FIRMWARE: self.on_firmware,
        }

    def on_firmware(self, value: int) -> bool:
        if value != 1:
            return False
        self.own_firmware = True
        log.info("screen firmware n3s, interface %d", value)
        return True

    def on_stop(self, value: int) -> bool:
        if value in (1, 0xF1):
            self.cancel()
        elif value == 0xF0:
            self.send("page printpause")
        else:
            return False
        return True

    def on_pause(self, value: int) -> bool:
        if value == 1:
            if self.print_state() == "printing":
                self.send("page pauseconfirm")
        elif value == 0xF1:
            self.send("page wait")
            self.gcode("PAUSE")
        else:
            return False
        return True

    def on_resume(self, value: int) -> bool:
        if value not in (1, 2):
            return False
        if value == 2 and not self.filament_present():
            return True
        if self.print_state() == "paused":
            self.send("page wait")
            self.gcode("RESUME")
            self.send("page printpause")
        return True

    def on_temp_screen(self, value: int) -> bool:
        if value in UNIT_STEPS:
            self.unit = UNIT_STEPS[value]
            self.axis_step = AXIS_STEPS[value - 4]
        elif value == 0xF1:
            self.gcode("TURN_OFF_HEATERS")
            self.set_fan(255)
        else:
            return False
        return True

    def on_cool_screen(self, value: int) -> bool:
        if value in (1, 2):
            self.set_target(NOZZLE if value == 1 else BED, 0)
            self.show_pretemps()
        elif value in (5, 6) or 9 <= value <= 12:
            nozzle, bed = self.presets[value - 5 if value < 9 else value - 9]
            self.set_target(NOZZLE, nozzle)
            self.set_target(BED, bed)
            if value >= 9:
                self.show_pretemps()
                self.send(f'pretemp.nozzle.txt="{self.target(NOZZLE)}"')
                self.send(f'pretemp.bed.txt="{self.target(BED)}"')
        elif 13 <= value <= 17:
            self.preset_select, self.unit = value - 13, 10
            self.show_preset()
            self.send("page tempsetvalue")
        else:
            return False
        return True

    def on_typed_temp(self, heater: str, value: int) -> None:
        self.set_target(heater, swap_bytes(value))
        self.show_pretemps(nozzle=heater == NOZZLE, bed=heater == BED)

    def on_preset_edit(self, index: int, value: int) -> bool:
        if value not in (1, 2):
            return False
        preset = self.presets[self.preset_select]
        delta = self.unit if value == 1 else -self.unit
        if index == 0:
            hi = min(280, self.max_temp[NOZZLE])
            lo = 140 if self.preset_select == LEVEL_PRESET else 160
            preset[0] = int(clamp(preset[0] + delta, lo, hi))
        else:
            preset[1] = int(clamp(preset[1] + delta, 50, min(110, self.max_temp[BED])))
        self.show_preset()
        return True

    def on_settings(self, value: int) -> bool:
        if value == 3:
            self.axis_step = 1.0
            self.send("page premove")
            self.send("premove.unit_move.val=2")
        elif value == 8:
            if self.sensor not in self.status:
                return False
            enable = not self.sensor_enabled()
            self.gcode(
                f"SET_FILAMENT_SENSOR SENSOR={self.sensor_name} ENABLE={int(enable)}"
            )
            self.status[self.sensor]["enabled"] = enable
            self.send(f"set.va1.val={int(enable)}")
        elif value == 9:
            self.send("page pretemp")
        elif value == 11:
            self.send("page set")
        else:
            return False
        return True

    def on_settings_back(self, value: int) -> bool:
        if value not in (4, 5, 6):
            return False
        if value == 6:
            self.preset_select = 0
        self.save_state()
        return True

    def on_bed_level(self, value: int) -> bool:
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

    def on_axis_page(self, value: int) -> bool:
        if value in AXIS_STEPS:
            self.axis_step = AXIS_STEPS[value]
        elif value == 4:
            self.send("page autohome")
            self.gcode("G28", lambda: self.send("page premove"))
        elif value in (5, 6, 7):
            self.gcode(f"G28 {'XYZ'[value - 5]}")
        else:
            return False
        return True

    def on_filament_check(self, value: int) -> bool:
        if value == 1:
            if not self.filament_present():
                self.send("page nofilament")
        elif value != 2:
            return False
        return True

    def on_store_memory(self, value: int) -> bool:
        if value != 0xF1:
            return False
        self.presets = [list(p) for p in self.default_presets]
        self.save_state()
        return True

    def on_print_file(self, value: int) -> bool:
        if value != 1:
            return False
        if self.selected:
            self.start_print(self.selected)
        return True
