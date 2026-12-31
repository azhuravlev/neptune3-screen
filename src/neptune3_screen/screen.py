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

from .files import FILE_COUNT, list_gcodes, read_preview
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
MODEL = 1  # Neptune 3 Pro: сетка 6×6
MESH_SIZE = 6
MESH_DATA, MESH_PROBE = "leveldata_36", "leveling_36"
LEVEL_INSET = 37.5
Z_STEPS = {4: (0.01, 1), 5: (0.1, 2), 6: (1.0, 3)}
UNIT_STEPS = {5: 1, 6: 5, 7: 10}
AXIS_STEPS = {1: 0.1, 2: 1.0, 3: 10.0}
AXIS_FEED = {"X": 3000, "Y": 3000, "Z": 600}
SPEED_LIMITS = {"feed": (10, 300), "flow": (100, 300), "fan": (0, 255)}
THUMB_BACKGROUND = (24, 28, 37)  # плитка превью и строки списка файлов
PREVIEW_SIZE, PREVIEW_COLORS = 160, 1024
LIST_SIZE, LIST_COLORS = 52, 128
TEXT_CHUNK = 512  # символов ColPic в одной команде, как у KlipperLCD
ROWS = 5  # строк на странице списка

KEY_MAIN_PAGE = 0x1002
KEY_ADJUSTMENT = 0x1004
KEY_PRINT_SPEED = 0x1006
KEY_STOP_PRINT = 0x1008
KEY_PAUSE_PRINT = 0x100A
KEY_RESUME_PRINT = 0x100C
KEY_Z_OFFSET = 0x1026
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
KEY_FILAMENT_LENGTH = 0x1054
KEY_FILAMENT_LOAD = 0x1056
KEY_FILAMENT_SPEED = 0x1058
KEY_FILAMENT_CHECK = 0x105E
KEY_POWER_CONTINUE = 0x105F
KEY_STORE_MEMORY = 0x1098
KEY_CHANGE_PAGE = 0x110E
KEY_FILE_BACK = 0x2183  # «назад» из списка файлов, page main экран делает сам
KEY_PRINT_FILE = 0x2198
KEY_SELECT_FILE = 0x2199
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


def mesh_index(x: int, y: int) -> int:
    """Номер точки в порядке зондирования, так экран нумерует поля сетки."""
    ascending = (MESH_SIZE & 1) ^ (y & 1)
    return y * MESH_SIZE + (x if ascending else MESH_SIZE - 1 - x)


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(value, hi))


def png_colpic(path: Path, size: int, colors: int) -> str | None:
    """ColPic из PNG-миниатюры Orca; кэш по mtime, считать в потоке."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    return thumbnail(path, mtime, size, THUMB_BACKGROUND, colors)


def list_page_of(value: int) -> int:
    """Страница списка после листания 0x2198: на fileP «назад» = 2P-1, «вперёд» = 2P."""
    return value // 2 + 1 if value % 2 == 0 else (value + 1) // 2 - 1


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
        self.settings: dict[str, dict] = {}
        self.rotation_distance = 0.0
        self.limit_select: str | None = None
        self.status: dict[str, dict] = {}
        self.booted = False
        self.files: list[str] = []
        self.macros: list[str] = []
        self.selected: str | None = None
        self.last_printed: str | None = None
        self.unit = 10  # шаг температуры и скорости
        self.temp_heater = NOZZLE
        self.speed_select = "feed"
        self.preset_select = 0
        self.z_step = 0.1
        self.axis_step = 1.0
        self.filament_length = 10
        self.filament_speed = 300  # мм/мин
        self.heat_wait = False
        self.own_firmware = False
        self.list_page = 0  # показанная страница списка файлов, 0 — список закрыт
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

    def z_offset(self) -> float:
        return self.get("gcode_move", "homing_origin", [0.0, 0.0, 0.0])[2]

    def target(self, heater: str) -> int:
        return int(self.get(heater, "target"))

    def temperature(self, heater: str) -> int:
        return int(self.get(heater, "temperature"))

    def fan_on(self) -> bool:
        return self.get("fan", "speed") > 0

    def light_on(self) -> bool:
        data = self.get(self.light, "color_data", [])
        return any(v > 0 for color in data for v in color)

    def sensor_enabled(self) -> bool:
        return bool(self.get(self.sensor, "enabled", False))

    def filament_present(self) -> bool:
        if self.sensor not in self.status or not self.sensor_enabled():
            return True
        return bool(self.get(self.sensor, "filament_detected", True))

    def homed(self, axes: str = "xyz") -> bool:
        homed = self.get("toolhead", "homed_axes", "")
        return all(a in homed for a in axes)

    def update_status(self, status: dict[str, dict]) -> None:
        old_state = self.print_state()
        old_mesh = self.get("bed_mesh", "probed_matrix", None)
        old_light = self.light_on()
        for name, fields in status.items():
            self.status.setdefault(name, {}).update(fields)
        if not self.booted:
            return
        state = self.print_state()
        if state != old_state:
            self.on_print_state(old_state, state)
        if self.get("bed_mesh", "probed_matrix", None) != old_mesh:
            self.show_mesh()
        if self.light_on() != old_light:
            self.show_light()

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

    def show_main_temps(self) -> None:
        for obj, field in ((NOZZLE, "nozzletemp"), (BED, "bedtemp")):
            self.send(
                f'main.{field}.txt="{self.temperature(obj)} / {self.target(obj)}"'
            )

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

    def show_z_offset(self, page: str) -> None:
        self.send(f"{page}.z_offset.val={round(self.z_offset() * 100)}")

    def show_mesh(self) -> None:
        matrix = self.get("bed_mesh", "probed_matrix", [])
        if len(matrix) != MESH_SIZE or any(len(row) != MESH_SIZE for row in matrix):
            return
        for y, row in enumerate(matrix):
            for x, z in enumerate(row):
                self.send(f"{MESH_DATA}.x{mesh_index(x, y)}.val={round(z * 100)}")

    def show_light(self) -> None:
        self.send(f"status_led2={int(self.light_on())}")

    def show_files(self) -> None:
        self.files = list_gcodes(self.gcodes_dir)
        for i in range(FILE_COUNT):
            name = display_name(self.files[i]) if i < len(self.files) else ""
            self.send(f'file{i // 5 + 1}.t{i}.txt="{name}"')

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

    def show_speed(self) -> None:
        self.send(f"adjustspeed.targetspeed.val={self.speed_value()}")

    def show_preset(self) -> None:
        nozzle, bed = self.presets[self.preset_select]
        self.send(f"tempsetvalue.nozzletemp.val={nozzle}")
        self.send(f"tempsetvalue.bedtemp.val={bed}")

    def show_filament_settings(self) -> None:
        self.send(f'prefilament.filamentlength.txt="{self.filament_length}"')
        self.send(f'prefilament.filamentspeed.txt="{self.filament_speed}"')

    def refresh(self) -> None:
        if self.sensor in self.status:
            self.send(f"set.va1.val={int(self.sensor_enabled())}")
        self.send(f"set.va0.val={int(self.fan_on())}")
        # своя прошивка не гасит экран, пока printing=1; стоковая отбросит команду
        self.send(f"printing={int(self.print_state() in ACTIVE_PRINT)}")
        self.show_main_temps()
        if self.heat_wait and self.temperature(NOZZLE) >= self.target(NOZZLE) - 5:
            self.heat_wait = False
            paused = self.print_state() == "paused"
            self.send("page adjusttemp" if paused else "page prefilament")
        if self.print_state() in ACTIVE_PRINT:
            self.show_print_data()

    async def boot(self) -> None:
        self.booted = False
        self.own_firmware = False  # своя прошивка ответит на page boot нажатием 0x4202
        self.send("page boot")
        self.send(f"main.va0.val={MODEL}")
        self.send(f'information.sversion.txt="{service_version()}"')
        self.show_mesh()
        self.show_z_offset("leveldata")
        for percent in range(101):
            if percent == 50 and not self.own_firmware:
                # сразу после сброса MCU ответ на первый page boot теряется; экран и так на boot
                self.send("page boot")
            self.send(f"boot.j0.val={percent}")
            await asyncio.sleep(self.boot_step_delay)
        self.send("page main")
        self.show_light()
        self.show_files()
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

    def show_list_page(self, page: int) -> None:
        self.list_page = page
        if self.own_firmware:
            self.spawn(self.list_thumbnails(page))

    async def list_thumbnails(self, page: int) -> None:
        """Миниатюры строк показанной страницы; бросает работу, если страницу сменили."""
        var = f"file{page}.thv.txt"
        for row in range(ROWS):
            index = (page - 1) * ROWS + row
            text = None
            if index < len(self.files):
                path = self.gcodes_dir / self.files[index]
                text = await asyncio.to_thread(png_colpic, path, LIST_SIZE, LIST_COLORS)
            if self.list_page != page:
                return
            if text:
                await self.send_text(var, text)
            self.show_picture(f"file{page}.th{row}", var, bool(text))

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

    def toggle_fan(self) -> None:
        self.set_fan(0 if self.fan_on() else 255)

    def toggle_light(self) -> None:
        on = not self.light_on()
        level = int(on)
        self.gcode(
            f"SET_LED LED={self.light_name} RED={level} GREEN={level} "
            # SYNC=0: не ждать очереди движений, иначе свет переключается с задержкой
            f"BLUE={level} WHITE={level} SYNC=0"
        )
        self.status.setdefault(self.light, {})["color_data"] = [[level] * 4]
        self.show_light()

    def speed_value(self) -> int:
        if self.speed_select == "flow":
            return round(self.get("gcode_move", "extrude_factor", 1.0) * 100)
        if self.speed_select == "fan":
            return round(self.get("fan", "speed") * 255)
        return round(self.get("gcode_move", "speed_factor", 1.0) * 100)

    def set_speed(self, select: str, value: int) -> None:
        self.speed_select = select
        value = int(clamp(value, *SPEED_LIMITS[select]))
        if select == "fan":
            self.set_fan(value)
        else:
            self.gcode(f"M220 S{value}" if select == "feed" else f"M221 S{value}")
            field = "speed_factor" if select == "feed" else "extrude_factor"
            self.status.setdefault("gcode_move", {})[field] = value / 100

    def set_z_offset(self, z: float) -> None:
        z = round(z, 3)
        move = " MOVE=1" if self.homed("z") else ""
        self.gcode(f"SET_GCODE_OFFSET Z={z:g}{move}")
        origin = list(self.get("gcode_move", "homing_origin", [0.0, 0.0, 0.0]))
        origin[2] = z
        self.status.setdefault("gcode_move", {})["homing_origin"] = origin
        self.show_z_offset("leveldata")
        self.show_z_offset("adjustzoffset")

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

    def extrude(self, distance: float) -> None:
        self.gcode(f"M83\nG1 E{distance:g} F{self.filament_speed}")

    def home_z(self) -> str:
        return "G28 Z" if self.homed() else "G28"

    def show_level_pages(self) -> None:
        self.send(f"page {MESH_DATA}")
        self.send(f"{MESH_PROBE}.tm0.en=0")
        self.send("leveling.tm0.en=0")

    def calibrate_done(self) -> None:
        self.show_level_pages()
        self.send("page warn_zoffset")

    def start_print(self, filename: str, index: int | None = None) -> None:
        if not self.filament_present():
            self.send("page nofilament")
            return
        if index is not None:
            self.send(f"file{index // 5 + 1}.t{index}.pco=65504")
        self.last_printed = filename
        name = display_name(filename)
        self.send(f'printpause.t0.txt="{name}"')
        self.send('printpause.printvalue.txt="0"')
        self.send("printpause.printprocess.val=0")
        self.show_z_offset("leveldata")
        self.send("page printpause")
        self.send("restFlag2=0")
        self.gcode("M220 S100")
        self.gcode(f'SDCARD_PRINT_FILE FILENAME="{filename}"')
        self.spawn(self.preview(self.gcodes_dir / filename))

    def cancel(self) -> None:
        self.send("page wait")
        self.gcode("CANCEL_PRINT")

    # Advanced settings: лимиты и шаги экструдера. Живут до перезапуска Klipper.

    def set_settings(self, settings: dict[str, dict]) -> None:
        """Настройки из configfile.settings: max_temp, лимиты Z/E, шаги экструдера."""
        self.settings = settings
        self.max_temp = {h: float(settings[h]["max_temp"]) for h in (NOZZLE, BED)}
        self.rotation_distance = float(settings[NOZZLE].get("rotation_distance", 0.0))

    def setting(self, section: str, option: str) -> float:
        return float(self.settings.get(section, {}).get(option, 0.0))

    def steps_per_mm(self) -> float:
        if not self.rotation_distance:
            return 0.0
        full_steps = self.setting(NOZZLE, "full_steps_per_rotation") or 200
        return full_steps * self.setting(NOZZLE, "microsteps") / self.rotation_distance

    def limit_values(self) -> list[int]:
        """X, Y, Z, E для выбранного лимита. X и Y в Klipper — один общий лимит."""
        if self.limit_select == "feed":
            xy = self.get("toolhead", "max_velocity")
            z = self.setting("printer", "max_z_velocity")
            e = self.setting(NOZZLE, "max_extrude_only_velocity")
        else:
            xy = self.get("toolhead", "max_accel")
            z = self.setting("printer", "max_z_accel")
            e = self.setting(NOZZLE, "max_extrude_only_accel")
        return [round(xy), round(xy), round(z), round(e)]

    def show_limits(self) -> None:
        for axis, value in zip(
            ("xaxis", "yaxis", "zaxis", "eaxis"), self.limit_values()
        ):
            self.send(f"speedsetvalue.{axis}.val={value}")

    def adjust_limit(self, value: int) -> bool:
        """17–20 уменьшают, 21–24 увеличивают лимит X, Y, Z, E; меняются только X/Y."""
        axis = (value - 17) % 4
        if axis >= 2:
            return False
        sign = 1 if value >= 21 else -1
        if self.limit_select == "feed":
            velocity = clamp(
                self.get("toolhead", "max_velocity") + sign * self.unit, 10, 1000
            )
            self.gcode(f"SET_VELOCITY_LIMIT VELOCITY={velocity:g}")
            self.status.setdefault("toolhead", {})["max_velocity"] = velocity
        else:
            accel = clamp(
                self.get("toolhead", "max_accel") + sign * self.unit * 10, 100, 20000
            )
            self.gcode(f"SET_VELOCITY_LIMIT ACCEL={accel:g}")
            self.status.setdefault("toolhead", {})["max_accel"] = accel
        return True

    def show_steps(self) -> None:
        self.send(f"motorsetvalue.motorvalue.val={round(self.steps_per_mm())}")

    def adjust_steps(self, delta: int) -> None:
        steps = max(self.steps_per_mm() + delta, 1)
        full_steps = self.setting(NOZZLE, "full_steps_per_rotation") or 200
        self.rotation_distance = full_steps * self.setting(NOZZLE, "microsteps") / steps
        self.gcode(
            "SET_EXTRUDER_ROTATION_DISTANCE EXTRUDER=extruder "
            f"DISTANCE={self.rotation_distance:.4f}"
        )
        self.show_steps()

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
            KEY_MAIN_PAGE: self.on_main_page,
            KEY_ADJUSTMENT: self.on_adjustment,
            KEY_PRINT_SPEED: lambda v: self.set_speed("feed", v),
            KEY_STOP_PRINT: self.on_stop,
            KEY_PAUSE_PRINT: self.on_pause,
            KEY_RESUME_PRINT: self.on_resume,
            KEY_Z_OFFSET: lambda v: self.set_z_offset(
                int.from_bytes(v.to_bytes(2, "big"), signed=True) / 100
            ),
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
            KEY_FILAMENT_LENGTH: self.on_filament_length,
            KEY_FILAMENT_LOAD: self.on_filament_load,
            KEY_FILAMENT_SPEED: self.on_filament_speed,
            KEY_FILAMENT_CHECK: self.on_filament_check,
            KEY_POWER_CONTINUE: self.on_power_continue,
            KEY_STORE_MEMORY: self.on_store_memory,
            KEY_CHANGE_PAGE: lambda v: self.show_z_offset("leveldata"),
            KEY_PRINT_FILE: self.on_print_file,
            KEY_SELECT_FILE: self.on_select_file,
            KEY_PRESET_NOZZLE: lambda v: self.on_preset_edit(0, v),
            KEY_PRESET_BED: lambda v: self.on_preset_edit(1, v),
            KEY_HARDWARE_TEST: lambda v: v == 0x0F,  # предложение теста, игнорируем
            KEY_CONSOLE: self.on_console_back,
            KEY_FIRMWARE: self.on_firmware,
            KEY_FILE_BACK: self.on_file_back,
        }

    def on_file_back(self, value: int) -> bool:
        if value != 10:
            return False
        self.list_page = 0  # миниатюры закрытого списка больше не шлём
        return True

    def on_firmware(self, value: int) -> bool:
        if value != 1:
            return False
        self.own_firmware = True
        log.info("screen firmware n3s, interface %d", value)
        return True

    def on_main_page(self, value: int) -> bool:
        if value == 1 and self.print_state() in ACTIVE_PRINT:
            # Стоковый интерфейс не ведёт с главной обратно на страницу печати
            name = display_name(self.get("print_stats", "filename", ""))
            self.send(f'printpause.t0.txt="{name}"')
            self.show_print_data()
            self.send("page printpause")
        elif value == 1:
            self.show_files()
            self.send("page file1" if self.files else "page nosdcard")
            if self.files:
                self.show_list_page(1)
        elif value == 2:
            self.cancel()
        elif value == 6:
            self.show_files()
        else:
            return False
        return True

    def on_adjustment(self, value: int) -> bool:
        if value == 1:
            self.temp_heater, self.unit = NOZZLE, 10
            self.send(f"adjusttemp.targettemp.val={self.target(NOZZLE)}")
            self.send("adjusttemp.va0.val=1")
            self.send("adjusttemp.va1.val=3")
        elif value == 2:
            self.send("page printpause")
        elif value == 3:
            self.toggle_fan()
        elif value == 4:
            self.toggle_light()
        elif value == 5:
            self.unit = 10
            self.send("page adjusttemp")
        elif value == 6:
            self.unit, self.speed_select = 10, "feed"
            self.show_speed()
            self.send("page adjustspeed")
        elif value == 7:
            self.z_step = 0.1
            self.send("adjustzoffset.zoffset_value.val=2")
            self.show_z_offset("adjustzoffset")
            self.send("page adjustzoffset")
        elif value in (8, 9, 10):
            select = {8: "feed", 9: "flow", 10: "fan"}[value]
            self.set_speed(select, 255 if select == "fan" else 100)
            self.show_speed()
        else:
            return False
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
        state = self.print_state()
        if value in (1, 2):
            if value == 2 and not self.filament_present():
                return True
            if state == "paused":
                self.send("page wait")
                self.gcode("RESUME")
                self.send("page printpause")
        elif value == 3:
            if state in ACTIVE_PRINT:
                self.send("page filamentresume")
            elif last := self.get("print_stats", "filename", "") or self.last_printed:
                self.start_print(last)
        elif value == 4:
            self.show_files()
        else:
            return False
        return True

    def on_temp_screen(self, value: int) -> bool:
        if value in (1, 3):
            self.temp_heater = NOZZLE if value == 1 else BED
            self.send(f"adjusttemp.targettemp.val={self.target(self.temp_heater)}")
        elif value in UNIT_STEPS:
            self.unit = UNIT_STEPS[value]
            self.axis_step = AXIS_STEPS[value - 4]
        elif value in (8, 9):
            delta = self.unit if value == 8 else -self.unit
            self.set_target(self.temp_heater, self.target(self.temp_heater) + delta)
            self.send(f"adjusttemp.targettemp.val={self.target(self.temp_heater)}")
        elif value in (10, 11, 12):
            self.speed_select = {10: "feed", 11: "flow", 12: "fan"}[value]
            self.show_speed()
        elif value in (13, 14):
            delta = self.unit if value == 13 else -self.unit
            self.set_speed(self.speed_select, self.speed_value() + delta)
            self.show_speed()
        elif value in (15, 16):
            self.limit_select, self.unit = ("feed" if value == 15 else "accel"), 10
            self.show_limits()
        elif 17 <= value <= 24:
            if self.limit_select is None:
                return False
            changed = self.adjust_limit(value)
            self.show_limits()
            return changed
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
        if value == 1:
            self.send("page autohome")
            self.send(f"leveling.va1.val={MODEL}")
            self.gcode("G28\nG1 Z0 F200", self.show_level_pages)
        elif value == 3:
            self.axis_step = 1.0
            self.send("page premove")
            self.send("premove.unit_move.val=2")
        elif value == 6:
            self.gcode("M84")
        elif value == 7:
            self.toggle_fan()
            self.send(f"set.va0.val={int(self.fan_on())}")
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
        elif value == 10:
            self.send("page prefilament")
            self.show_filament_settings()
        elif value == 11:
            self.send("page set")
        elif value == 12:
            self.send("page warn_rdlevel")
        elif value == 13:
            # Advanced settings; восстановления после сбоя питания в Klipper нет
            self.send("multiset.plrbutton.val=0")
            self.send("page multiset")
        else:
            return False
        return True

    def on_settings_back(self, value: int) -> bool:
        if value == 1:
            # «назад» из калибровки: смещение действует до перезапуска, сохраняет только кнопка Save
            if self.homed("z"):
                self.gcode("G1 Z15 F1000")
        elif value == 7:
            # Save на своей прошивке; SAVE_CONFIG перезапускает Klipper, во время печати нельзя
            if self.print_state() in ACTIVE_PRINT:
                log.warning("SAVE_CONFIG refused while printing")
            else:
                self.gcode("Z_OFFSET_APPLY_PROBE\nSAVE_CONFIG")
        elif value == 2:
            self.gcode("BED_MESH_PROFILE LOAD=default")
        elif value in (4, 5, 6):
            if value == 6:
                self.preset_select = 0
            self.save_state()
        else:
            return False
        return True

    def on_bed_level(self, value: int) -> bool:
        if value == 1:
            self.gcode(f"{self.home_z()}\nG1 Z0 F200", self.show_level_pages)
        elif value in (2, 3):
            delta = self.z_step if value == 2 else -self.z_step
            self.set_z_offset(self.z_offset() + delta)
        elif value in Z_STEPS:
            self.z_step, shown = Z_STEPS[value]
            self.send(f"adjustzoffset.zoffset_value.val={shown}")
        elif value == 8:
            self.toggle_light()
        elif value == 9:
            nozzle, bed = self.presets[LEVEL_PRESET]
            self.gcode(
                f"M140 S{bed}\nM104 S{nozzle}\nG28\nM190 S{bed}\nM109 S{nozzle}\n"
                "BED_MESH_CALIBRATE",
                self.calibrate_done,
            )
        elif value == 10:
            self.show_print_data()
        elif value == 11:
            self.show_main_temps()
        elif value == 12:
            if self.booted:
                self.send("tm0.en=0")
                self.send("va0.val=0")
                self.send("tm1.en=1")
                self.send(f"main.va0.val={MODEL}")
        elif value == 13:
            self.gcode(f"{self.home_z()}\nG1 Z0 F200")
        elif 14 <= value <= 19:
            # Левый край спереди назад, затем правый сзади вперёд
            p = value - 14
            max_x, max_y = self.get("toolhead", "axis_maximum", [0.0] * 4)[:2]
            x = LEVEL_INSET if p < 3 else max_x - LEVEL_INSET
            ys = (LEVEL_INSET, max_y / 2, max_y - LEVEL_INSET)
            y = ys[p if p < 3 else 5 - p]
            self.gcode(f"G1 Z3 F600\nG1 X{x:g} Y{y:g} F8000\nG1 Z0 F200")
        elif value == 20:
            self.gcode("BED_MESH_CLEAR")
        elif value == 21:
            self.gcode("BED_MESH_PROFILE SAVE=default\nSAVE_CONFIG")
        elif value == 22:
            self.send(f"main.va0.val={MODEL}")
            name = display_name(self.get("print_stats", "filename", ""))
            self.send(f'printpause.t0.txt="{name}"')
            self.show_progress()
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

    def on_filament_length(self, value: int) -> None:
        self.filament_length = swap_bytes(value)
        self.send(f'prefilament.filamentlength.txt="{self.filament_length}"')

    def on_filament_speed(self, value: int) -> None:
        self.filament_speed = swap_bytes(value)
        self.send(f'prefilament.filamentspeed.txt="{self.filament_speed}"')

    def on_filament_load(self, value: int) -> bool:
        if value in (1, 2):
            if self.print_state() == "printing":
                self.send("page warn1_filament")
            elif not self.get(NOZZLE, "can_extrude", False):
                self.send("page warn2_filament")
            else:
                self.extrude(
                    -self.filament_length if value == 1 else self.filament_length
                )
        elif value in (14, 15):
            self.extrude(-self.filament_length if value == 14 else self.filament_length)
        elif value == 5:
            self.set_target(NOZZLE, self.presets[0][0])
            self.send("page heatfilament")
            self.heat_wait = True
        elif value == 6:
            self.filament_length = 10
            self.send("page prefilament")
            self.heat_wait = True
        elif value == 8:
            self.filament_length = 10
        elif value == 9:
            self.send("page wait")
            self.gcode("PAUSE")
        elif value == 10:
            self.send("page main")
        elif value == 11:
            self.unit = 10
            self.show_steps()
        elif value in (12, 13):
            self.adjust_steps(self.unit if value == 12 else -self.unit)
        elif value == 0xF1:
            self.set_target(NOZZLE, 0)
            self.filament_length = 10
        else:
            return False
        return True

    def on_filament_check(self, value: int) -> bool:
        if value == 1:
            if not self.filament_present():
                self.send("page nofilament")
        elif value == 2:
            self.filament_length = 10
        else:
            return False
        return True

    def on_power_continue(self, value: int) -> bool:
        """Восстановление после сбоя питания: в Klipper его нет, индикатор держим выкл."""
        if value != 3:
            return False
        self.send("multiset.plrbutton.val=0")
        return True

    def on_store_memory(self, value: int) -> bool:
        if value != 0xF1:
            return False
        self.presets = [list(p) for p in self.default_presets]
        self.save_state()
        self.send(f"main.va0.val={MODEL}")
        return True

    def on_select_file(self, value: int) -> bool:
        if not 1 <= value <= len(self.files):
            return False
        self.selected = self.files[value - 1]
        self.list_page = 0
        name = display_name(self.selected)
        self.send(f'askprint.t0.txt="{name}"')
        self.send(f'printpause.t0.txt="{name}"')
        self.send("page askprint")
        self.spawn(self.askprint_preview(self.gcodes_dir / self.selected))
        return True

    def on_print_file(self, value: int) -> bool:
        if value == 1:
            if self.selected:
                index = (
                    self.files.index(self.selected)
                    if self.selected in self.files
                    else None
                )
                self.start_print(self.selected, index)
        elif value == 10:
            self.list_page = 0
            self.send("page main")
        elif 2 <= value <= 9:  # листание: страницу экран меняет сам
            self.show_list_page(list_page_of(value))
        else:
            return False
        return True
