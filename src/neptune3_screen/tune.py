"""Страница tune во время печати: величина, шаг, ▲▼ и Apply to probe для Z."""

from .core import BED, BLUE, NOZZLE, TILE, Handler, clamp
from .dialog import Button, Dialog

TUNE_PAGE = 31
KEY_TUNE = 0x5005
QUANTITIES = ("nozzle", "bed", "fan", "speed", "flow", "z")  # кнопки 1–6
STEPS = {"temp": (1, 5, 10), "percent": (1, 5, 10), "z": (0.01, 0.05, 0.1)}
LABELS = {
    "nozzle": "Nozzle target, °C",
    "bed": "Bed target, °C",
    "fan": "Part fan, %",
    "speed": "Speed, %",
    "flow": "Flow, %",
    "z": "Z offset, mm",
}
HEATERS = {"nozzle": NOZZLE, "bed": BED}
# M220 и M221: пределы в процентах и поле gcode_move
FACTORS = {
    "speed": ("M220", 10, 300, "speed_factor"),
    "flow": ("M221", 50, 200, "extrude_factor"),
}


def kind(quantity: str) -> str:
    return "temp" if quantity in HEATERS else "z" if quantity == "z" else "percent"


class Tune(Dialog):
    tune_step = 0  # индекс в STEPS

    def register(self) -> dict[int, Handler]:
        return {KEY_TUNE: self.on_tune}

    def pages(self) -> dict:
        return {TUNE_PAGE: self.show_tune}

    def step(self) -> float:
        return STEPS[kind(self.tune_select)][self.tune_step]

    def tune_value(self) -> float:
        q = self.tune_select
        if q in HEATERS:
            return self.target(HEATERS[q])
        if q == "fan":
            return round(self.get("fan", "speed") * 100)
        if q in FACTORS:
            return round(self.get("gcode_move", FACTORS[q][3], 1.0) * 100)
        return self.get("gcode_move", "homing_origin", [0.0, 0.0, 0.0])[2]

    def show_tune(self) -> None:
        q = self.tune_select
        value = self.tune_value()
        text = f"{value:.2f}" if q == "z" else f"{value:.0f}"
        self.send(f'tune.tvalue.txt="{text}"')
        self.send(f'tune.tunit.txt="{LABELS[q]}"')
        for i, name in enumerate(QUANTITIES, 1):
            self.send(f"tune.b{i}.bco={BLUE if name == q else TILE}")
        for i, step in enumerate(STEPS[kind(q)], 1):
            self.send(f'tune.bs{i}.txt="{step:g}"')
            self.send(f"tune.bs{i}.bco={BLUE if i - 1 == self.tune_step else TILE}")
        self.send(f"vis bapply,{int(q == 'z')}")

    def change(self, sign: int) -> None:
        q, step = self.tune_select, self.step() * sign
        if q in HEATERS:
            self.set_target(HEATERS[q], self.target(HEATERS[q]) + step)
        elif q == "fan":
            percent = clamp(self.tune_value() + step, 0, 100)
            self.set_fan(round(percent * 2.55))
        elif q in FACTORS:
            command, lo, hi, field = FACTORS[q]
            percent = int(clamp(self.tune_value() + step, lo, hi))
            self.gcode(f"{command} S{percent}")
            self.status.setdefault("gcode_move", {})[field] = percent / 100
        else:
            self.gcode(f"SET_GCODE_OFFSET Z_ADJUST={step:+g} MOVE=1")
            move = self.status.setdefault("gcode_move", {})
            origin = list(move.get("homing_origin", [0.0, 0.0, 0.0]))
            origin[2] = round(origin[2] + step, 3)
            move["homing_origin"] = origin

    def apply_probe(self) -> None:
        self.gcode(
            "Z_OFFSET_APPLY_PROBE",
            then=lambda: self.ask(
                "Z offset applied",
                "Run SAVE_CONFIG after the print to keep it.",
                [Button("OK")],
            ),
        )

    def on_tune(self, value: int) -> bool:
        if value == 0:
            self.send("page printpause")
            return True
        if 1 <= value <= len(QUANTITIES):
            new = QUANTITIES[value - 1]
            if kind(new) != kind(self.tune_select):
                self.tune_step = 0
            self.tune_select = new
        elif 7 <= value <= 9:
            self.tune_step = value - 7
        elif value in (10, 11):
            self.change(1 if value == 10 else -1)
        elif value == 12 and self.tune_select == "z":
            self.apply_probe()
        else:
            return False
        self.show_tune()
        return True
