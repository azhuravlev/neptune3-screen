"""Подготовка: преднагрев и пресеты, оси и homing (страницы pretemp, tempsetvalue, premove)."""

import json
import logging

from .core import BED, NOZZLE, Core, Handler, clamp, swap_bytes

log = logging.getLogger(__name__)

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


class Prepare(Core):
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
                self.send(
                    f'pretemp.{field}.txt="{self.temperature(obj)} / {self.target(obj)}"'
                )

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
