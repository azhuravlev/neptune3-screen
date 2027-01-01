"""Подготовка: раздел prepare, филамент, позиции, преднагрев и пресеты, оси.

Страницы prepare, filament и positions — n3s-3 (общий адрес 0x5007);
pretemp, tempsetvalue и premove сохраняют адреса Elegoo.
"""

import json
import logging

from .core import (
    ACTIVE_PRINT,
    AMBER,
    BED,
    BLUE,
    CAPTION,
    DIM,
    NOZZLE,
    TEXT,
    TILE,
    Handler,
    clamp,
    swap_bytes,
)
from .dialog import Button, Dialog

log = logging.getLogger(__name__)

PREPARE_PAGE, FILAMENT_PAGE, POSITIONS_PAGE = 66, 71, 72
TEMPSET_PAGE = 32  # пресеты (Settings → Temperature presets)
PREPARE_PAGES = {1: "premove", 2: "pretemp", 3: "filament", 4: "positions"}
FILAMENT_PRESETS = 4  # PLA, ABS, PETG, TPU
LENGTHS = {21: 10, 22: 50, 23: 100}
PURGE = 50
EXTRUDE_FEED = 300  # мм/мин = 5 мм/с
POSITION_FEED = 6000
POSITION_ROWS = 6
LEVEL_PRESET = 4
UNIT_STEPS = {5: 1, 6: 5, 7: 10}
AXIS_STEPS = {1: 0.1, 2: 1.0, 3: 10.0}
AXIS_FEED = {"X": 3000, "Y": 3000, "Z": 600}

KEY_TEMP_SCREEN = 0x1030
KEY_COOL_SCREEN = 0x1032
KEY_HOTEND_TEMP = 0x1034
KEY_BED_TEMP = 0x103A
KEY_SETTINGS_BACK = 0x1040
KEY_AXIS_PAGE = 0x1046
KEY_X_MOVE = 0x1048
KEY_Y_MOVE = 0x104A
KEY_Z_MOVE = 0x104C
KEY_STORE_MEMORY = 0x1098
KEY_PRESET_NOZZLE = 0x2200
KEY_PRESET_BED = 0x2201


class Prepare(Dialog):
    filament_preset = 0
    extrude_length = 10

    def page_keys(self) -> dict[int, Handler]:
        return {
            PREPARE_PAGE: self.on_prepare,
            FILAMENT_PAGE: self.on_filament,
            POSITIONS_PAGE: self.on_positions,
        }

    def pages(self) -> dict:
        return {
            FILAMENT_PAGE: self.show_filament,
            POSITIONS_PAGE: self.show_positions,
            TEMPSET_PAGE: self.show_tempset,
        }

    def show_tempset(self) -> None:
        """Пресеты в строках tempset: «200° / 60°»; меняются только правкой пресета."""
        if self.page_fresh:
            for i, (nozzle, bed) in enumerate(self.presets):
                self.send(f'tempset.tv{i}.txt="{nozzle}° / {bed}°"')

    # Раздел prepare

    def on_prepare(self, value: int) -> bool:
        if value == 0:
            self.send("page main")
        elif value in PREPARE_PAGES:
            if value == 1:  # premove открывается с шагом 1 мм, как из старого меню
                self.axis_step = 1.0
            self.send(f"page {PREPARE_PAGES[value]}")
            if value == 1:
                self.send("premove.unit_move.val=2")
        elif value == 5:
            self.gcode("G28")
        elif value == 6:
            if self.print_state() not in ACTIVE_PRINT:
                self.gcode("M84")
        else:
            return False
        return True

    # Филамент: макросы хозяина и ручная экструзия

    def filament_temp(self) -> int:
        return self.presets[self.filament_preset][0]

    def macro_allowed(self, name: str) -> bool:
        """Load/Unload: макрос есть и печати нет или она на паузе."""
        return name in self.all_macros and self.print_state() != "printing"

    def show_filament(self) -> None:
        nozzle = f"Nozzle {self.temperature(NOZZLE)}° » {self.target(NOZZLE)}"
        self.send(f'filament.tnoz.txt="{nozzle}"')
        for i in range(FILAMENT_PRESETS):
            self.send(
                f"filament.bp{i + 1}.bco={BLUE if i == self.filament_preset else TILE}"
            )
        for name, macro in (("bload", "LOAD_FILAMENT"), ("bunload", "UNLOAD_FILAMENT")):
            self.send(
                f"filament.{name}.pco={TEXT if self.macro_allowed(macro) else DIM}"
            )
        for value, length in LENGTHS.items():
            chosen = length == self.extrude_length
            self.send(f"filament.bl{value - 20}.bco={BLUE if chosen else TILE}")
        if "LOAD_FILAMENT" not in self.all_macros:
            hint = "No LOAD_FILAMENT macro"
        else:
            hint = f"Preset nozzle {self.filament_temp()}°"
        self.send(f'filament.thint.txt="{hint}"')

    def extrude(self, length: float) -> None:
        if self.print_state() == "printing":
            return
        temp = self.filament_temp()
        if self.temperature(NOZZLE) < self.min_extrude_temp:
            self.ask(
                "Nozzle is cold",
                f"Extrusion needs at least {self.min_extrude_temp:g}°. "
                f"Heat to {temp}°?",
                [
                    Button(
                        f"Heat to {temp}°", AMBER, lambda: self.set_target(NOZZLE, temp)
                    ),
                    Button("Cancel"),
                ],
            )
            return
        self.gcode(f"M83\nG1 E{length:g} F{EXTRUDE_FEED}")

    def on_filament(self, value: int) -> bool:
        if value == 0:
            self.send("page prepare")
            return True
        if 11 <= value < 11 + FILAMENT_PRESETS:
            self.filament_preset = value - 11
        elif value in (1, 2):
            macro = "LOAD_FILAMENT" if value == 1 else "UNLOAD_FILAMENT"
            if self.macro_allowed(macro):
                self.gcode(f"{macro} TEMP={self.filament_temp()}")
        elif value in LENGTHS:
            self.extrude_length = LENGTHS[value]
        elif value in (3, 4):
            self.extrude(self.extrude_length if value == 3 else -self.extrude_length)
        elif value == 5:
            self.extrude(PURGE)
        else:
            return False
        if self.page == FILAMENT_PAGE:  # диалог холодного сопла уже сменил страницу
            self.show_filament()
        return True

    # Позиции из конфига

    def position_names(self) -> list[str]:
        return list(self.config.positions)[:POSITION_ROWS]

    def show_positions(self) -> None:
        names = self.position_names()
        for i in range(POSITION_ROWS):
            if i < len(names):
                axes = self.config.positions[names[i]]
                coords = " ".join(f"{a.upper()}{v:g}" for a, v in axes.items())
                text = f" {names[i]}\\r {coords}"
            else:
                text = (
                    " No positions.\\r Add [position name] to config"
                    if not names and i == 0
                    else ""
                )
            self.send(f'positions.b{i + 1}.txt="{text}"')
            self.send(f"positions.b{i + 1}.pco={TEXT if names else CAPTION}")

    def on_positions(self, value: int) -> bool:
        if value == 0:
            self.send("page prepare")
            return True
        if not 1 <= value <= POSITION_ROWS:
            return False
        names = self.position_names()
        if value <= len(names) and self.print_state() not in ACTIVE_PRINT:
            axes = self.config.positions[names[value - 1]]
            move = " ".join(f"{a.upper()}{v:g}" for a, v in axes.items())
            self.gcode(f"{self.home_first()}G90\nG1 {move} F{POSITION_FEED}")
        return True

    def register(self) -> dict[int, Handler]:
        return {
            KEY_TEMP_SCREEN: self.on_temp_screen,
            KEY_COOL_SCREEN: self.on_cool_screen,
            KEY_HOTEND_TEMP: lambda v: self.on_typed_temp(NOZZLE, v),
            KEY_BED_TEMP: lambda v: self.on_typed_temp(BED, v),
            KEY_SETTINGS_BACK: self.on_preset_save,
            KEY_AXIS_PAGE: self.on_axis_page,
            KEY_X_MOVE: lambda v: self.move_axis(0, v == 1),
            KEY_Y_MOVE: lambda v: self.move_axis(1, v == 1),
            KEY_Z_MOVE: lambda v: self.move_axis(2, v == 1),
            KEY_STORE_MEMORY: self.on_store_memory,
            KEY_PRESET_NOZZLE: lambda v: self.on_preset_edit(0, v),
            KEY_PRESET_BED: lambda v: self.on_preset_edit(1, v),
        }

    # Температуры

    def show_pretemps(self, nozzle: bool = True, bed: bool = True) -> None:
        for obj, field, shown in (
            (NOZZLE, "nozzletemp", nozzle),
            (BED, "bedtemp", bed),
        ):
            if shown:
                text = f"{self.temperature(obj)} / {self.target(obj)}"
                self.send(f'pretemp.{field}.txt="{text}"')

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

    # Пресеты

    def show_preset(self) -> None:
        nozzle, bed = self.presets[self.preset_select]
        self.send(f"tempsetvalue.nozzletemp.val={nozzle}")
        self.send(f"tempsetvalue.bedtemp.val={bed}")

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

    def on_preset_save(self, value: int) -> bool:
        if value not in (4, 5, 6):
            return False
        if value == 6:
            self.preset_select = 0
        self.save_state()
        return True

    def on_store_memory(self, value: int) -> bool:
        if value != 0xF1:
            return False
        self.presets = [list(p) for p in self.default_presets]
        self.save_state()
        return True

    def load_state(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            state = json.loads(self.state_path.read_text())
            # Файл мог быть записан версией с меньшим числом пресетов
            for i, (nozzle, bed) in enumerate(state["presets"][: len(self.presets)]):
                self.presets[i] = [int(nozzle), int(bed)]
            # 0.3 истории не писал
            self.history = [j for j in state.get("history", []) if isinstance(j, dict)]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("cannot read %s: %s", self.state_path, e)

    def save_state(self) -> None:
        """Пресеты и история печатей в файл состояния."""
        if not self.state_path:
            return
        state = {"presets": self.presets, "history": self.history}
        try:
            self.state_path.write_text(json.dumps(state))
        except OSError as e:
            log.warning("cannot write %s: %s", self.state_path, e)

    # Оси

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
