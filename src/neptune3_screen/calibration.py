"""Калибровка командами Klipper: карта стола, Z-offset зонда, винты, PID (общий адрес 0x5006)."""

from .core import (
    ACTIVE_PRINT,
    AMBER,
    BED,
    BLUE,
    CAPTION,
    GREEN,
    NOZZLE,
    RED,
    TILE,
    Handler,
    clamp,
    rgb565,
)
from .dialog import Button, Dialog

MESH_PAGE, ZPROBE_PAGE, SCREWS_PAGE, PID_PAGE, CALIB_PAGE = 61, 62, 63, 64, 65
WAIT_PAGE = 27
CALIB_PAGES = {1: "mesh", 2: "zprobe", 3: "screws", 4: "pid"}
GRID_X, GRID_Y, GRID_SIZE = 16, 60, 240  # пустой квадрат на странице mesh
LEVEL_PRESET = 4
ZPROBE_STEPS = (0.01, 0.1, 1.0)
PID_STEP = 5
PID_DEFAULTS = {NOZZLE: 210, BED: 60}
HEAT_TOLERANCE = 2  # °C: прогрев перед картой считается законченным
PROBING_TEXT = "Probing mesh...\\rOnly E-stop can stop it"
NOT_WHILE_PRINTING = "Not available while printing"
SAVE_CONFIG_NOTE = "SAVE_CONFIG restarts Klipper."
INCLUDE_HINT = "Add [include neptune3-screen.cfg]\\rto printer.cfg for Measure"
# угол схемы стола: ts1 far left, ts2 far right, ts3 close left, ts4 close right
CORNERS = ("far left", "far right", "close left", "close right")


def scale_color(t: float) -> int:
    """Синий -> зелёный -> красный по доле t от минимума к максимуму."""
    t = clamp(t, 0.0, 1.0)
    if t < 0.5:
        k = t * 2
        return rgb565(
            int(47 * (1 - k) + 46 * k),
            int(129 * (1 - k) + 160 * k),
            int(247 * (1 - k) + 67 * k),
        )
    k = (t - 0.5) * 2
    return rgb565(
        int(46 * (1 - k) + 220 * k),
        int(160 * (1 - k) + 53 * k),
        int(67 * (1 - k) + 69 * k),
    )


def homed_script(command: str) -> str:
    """Команда, опускающая сопло к столу, всегда после G28: homed_axes «xyz»
    не гарантирует верного Z (сопло продавливало стол на Z-offset)."""
    return f"G28\n{command}"


def turn_minutes(adjust: str) -> int:
    """`CW 00:15` / `00:15` (обороты:минуты) -> минуты."""
    try:
        turns, minutes = adjust.split()[-1].split(":")
        return int(turns) * 60 + int(minutes)
    except (ValueError, IndexError):
        return 0


class Calibration(Dialog):
    wait_text = "Please wait"
    mesh_drawn: list | None = (
        None  # нарисованная карта: перерисовка только при изменении
    )
    mesh_loaded = ""  # профиль, загруженный с экрана, пока открыта mesh
    mesh_heating = False  # прогрев перед картой: сервис ждёт температур сам
    zprobe_step = 1
    screws_manual = False
    screw_index = 0
    screws_adjusted = False  # в этом проходе был ADJUSTED: Klipper начнёт проход заново
    pid_heater = NOZZLE
    pid_running = False
    pid_done = False

    def page_keys(self) -> dict[int, Handler]:
        return {
            CALIB_PAGE: self.on_calib,
            MESH_PAGE: self.on_mesh,
            ZPROBE_PAGE: self.on_zprobe,
            SCREWS_PAGE: self.on_screws,
            PID_PAGE: self.on_pid,
            WAIT_PAGE: self.on_wait,
        }

    def pages(self) -> dict:
        return {
            WAIT_PAGE: self.show_wait,
            MESH_PAGE: self.show_mesh,
            ZPROBE_PAGE: self.show_zprobe,
            SCREWS_PAGE: self.show_screws,
            PID_PAGE: self.show_pid,
        }

    def busy(self) -> bool:
        """Печать или пауза: калибровка и SAVE_CONFIG запрещены, экран объясняет почему."""
        if self.print_state() not in ACTIVE_PRINT:
            return False
        self.ask(
            NOT_WHILE_PRINTING, "Finish or cancel the print first.", [Button("OK")]
        )
        return True

    def wait(self, text: str) -> None:
        """Страница ожидания; текст уходит, когда она сообщит о показе."""
        self.wait_text = text
        self.send("page wait")

    def on_status(self, changed: dict[str, dict]) -> None:
        """Прогрев перед картой идёт по статусу Klipper, какая бы страница ни была."""
        super().on_status(changed)
        if not self.mesh_heating:
            return
        if (
            self.get("webhooks", "state", "ready") != "ready"
            or self.print_state() in ACTIVE_PRINT
        ):
            self.mesh_heating = False  # shutdown или печать: карту уже не снимаем
        elif self.heated():
            self.probe_mesh()

    def show_wait(self) -> None:
        """Текст ожидания; при прогреве перед картой — ещё температуры и Cancel."""
        if self.page_fresh:
            self.send(f'wait.t1.txt="{self.wait_text}"')
        if self.page_fresh or self.mesh_heating:
            temps = (
                " · ".join(
                    f"{self.temperature(h)}/{self.target(h)}°" for h in (NOZZLE, BED)
                )
                if self.mesh_heating
                else ""
            )
            self.send(f'wait.ttemp.txt="{temps}"')
            self.send(f"vis bcancel,{int(self.mesh_heating)}")

    def on_wait(self, value: int) -> bool:
        if value != 1:
            return False
        if self.mesh_heating:
            self.cancel_mesh_heat()
        return True

    def save_config(self, title: str) -> None:
        self.ask(
            title,
            SAVE_CONFIG_NOTE,
            [Button("Save", GREEN, lambda: self.gcode("SAVE_CONFIG")), Button("Later")],
        )

    def on_calib(self, value: int) -> bool:
        if value == 0:
            self.send("page main")
        elif value in CALIB_PAGES:
            self.send(f"page {CALIB_PAGES[value]}")
        else:
            return False
        return True

    # Карта стола

    def mesh_matrix(self) -> list[list[float]]:
        matrix = self.get("bed_mesh", "probed_matrix", None) or []
        if not matrix or not matrix[0]:
            matrix = self.get("bed_mesh", "mesh_matrix", None) or []
        return matrix if matrix and matrix[0] else []

    def show_profile(self) -> None:
        """Строка профиля: после загрузки с экрана — зелёное «<имя> loaded», иначе имя."""
        if self.mesh_loaded:
            self.send(f'mesh.tprof.txt="{self.mesh_loaded} loaded"')
            self.send(f"mesh.tprof.pco={GREEN}")
        else:
            name = self.get("bed_mesh", "profile_name", "") or ""
            self.send(f'mesh.tprof.txt="{name}"')
            self.send(f"mesh.tprof.pco={CAPTION}")

    def show_mesh(self) -> None:
        matrix = self.mesh_matrix()
        if not self.page_fresh and matrix == self.mesh_drawn:
            return
        self.mesh_drawn = matrix
        if (
            self.page_fresh is False
        ):  # карта сменилась на показанной странице: стереть старую
            self.send("ref 0")
        self.show_profile()
        if not matrix:
            self.send('mesh.tstats.txt="No mesh"')
            return
        values = [v for row in matrix for v in row]
        lo, hi = min(values), max(values)
        rows, cols = len(matrix), len(matrix[0])
        w, h = GRID_SIZE // cols, GRID_SIZE // rows
        x0 = GRID_X + (GRID_SIZE - w * cols) // 2
        y0 = GRID_Y + (GRID_SIZE - h * rows) // 2
        for r, row in enumerate(matrix):
            y = y0 + (rows - 1 - r) * h  # строка 0 — передний край стола, внизу
            for c, value in enumerate(row):
                t = (value - lo) / (hi - lo) if hi > lo else 0.5
                self.send(
                    f"fill {x0 + c * w + 1},{y + 1},{w - 2},{h - 2},{scale_color(t)}"
                )
        self.send(f'mesh.tstats.txt="min {lo:.2f}  max {hi:.2f}  range {hi - lo:.2f}"')

    def mesh_profiles(self) -> None:
        names = list(self.get("bed_mesh", "profiles", {}) or {})
        if not names:
            self.ask("Profiles", "No saved profiles.", [Button("OK")])
            return
        active = self.get("bed_mesh", "profile_name", "") or "none"
        # ponytail: три кнопки диалога — три профиля; больше понадобится — своя страница списка
        self.ask(
            "Profiles",
            f"Active: {active}",
            [
                Button(
                    n,
                    BLUE if n == active else TILE,
                    lambda n=n: self.profile_actions(n),
                )
                for n in names[:3]
            ],
        )

    def profile_actions(self, name: str) -> None:
        self.ask(
            name,
            "Load this mesh or remove the profile.",
            [
                Button("Load", GREEN, lambda: self.load_profile(name)),
                Button("Remove", RED, lambda: self.remove_profile(name)),
                Button("Cancel"),
            ],
        )

    def load_profile(self, name: str) -> None:
        """Загрузить профиль; mesh остаётся открытой и крупно подтверждает загрузку."""
        self.mesh_loaded = name
        self.gcode(f"BED_MESH_PROFILE LOAD={name}")

    def remove_profile(self, name: str) -> None:
        self.ask(
            f"Remove {name}?",
            "The profile stays in printer.cfg until SAVE_CONFIG.",
            [
                Button(
                    "Remove", RED, lambda: self.gcode(f"BED_MESH_PROFILE REMOVE={name}")
                ),
                Button("Cancel"),
            ],
        )

    def mesh_calibrate(self) -> None:
        if self.busy():
            return
        nozzle, bed = self.presets[LEVEL_PRESET]
        self.ask(
            "Bed mesh",
            "Heat before probing?",
            [
                Button(f"Heat {nozzle}°/{bed}°", AMBER, lambda: self.run_mesh(True)),
                Button("No heat", TILE, lambda: self.run_mesh(False)),
                Button("Cancel"),
            ],
        )

    def run_mesh(self, heat: bool) -> None:
        """Прогрев без M190/M109: они держат очередь G-кода, и отменить их нельзя."""
        if not heat:
            self.probe_mesh()
            return
        nozzle, bed = self.presets[LEVEL_PRESET]
        self.set_target(NOZZLE, nozzle)
        self.set_target(BED, bed)
        self.mesh_heating = True
        self.wait("Heating for mesh...")

    def heated(self) -> bool:
        return all(
            abs(self.temperature(h) - self.target(h)) <= HEAT_TOLERANCE
            for h in (NOZZLE, BED)
        )

    def cancel_mesh_heat(self) -> None:
        self.mesh_heating = False
        self.gcode("TURN_OFF_HEATERS")
        self.send("page mesh")

    def probe_mesh(self) -> None:
        self.mesh_heating = False
        self.wait(PROBING_TEXT)
        self.gcode(
            homed_script("BED_MESH_CALIBRATE"), then=lambda: self.send("page mesh")
        )

    def mesh_save(self) -> None:
        if self.busy() or not self.mesh_matrix():
            return
        current = self.get("bed_mesh", "profile_name", "") or "default"
        other = "default-hot" if current != "default-hot" else "default"
        self.ask(
            "Save mesh",
            f"Save to a profile and run SAVE_CONFIG. {SAVE_CONFIG_NOTE}",
            [
                Button(f"Save as {current}", GREEN, lambda: self.save_mesh(current)),
                Button(f"Save as {other}", TILE, lambda: self.save_mesh(other)),
                Button("Cancel"),
            ],
        )

    def save_mesh(self, name: str) -> None:
        self.gcode(
            f"BED_MESH_PROFILE SAVE={name}", then=lambda: self.gcode("SAVE_CONFIG")
        )

    def on_mesh(self, value: int) -> bool:
        if value == 0:
            self.mesh_loaded = ""  # надпись о загрузке живёт, пока открыта mesh
            self.send("page calib")
        elif value == 1:
            self.mesh_profiles()
        elif value == 2:
            self.mesh_calibrate()
        elif value == 3:
            self.gcode("BED_MESH_CLEAR")
        elif value == 4:
            self.mesh_save()
        else:
            return False
        return True

    # Z-offset зонда

    def probing(self) -> bool:
        return bool(self.get("manual_probe", "is_active", False))

    def show_zprobe(self) -> None:
        active = self.probing()
        z = self.get("manual_probe", "z_position", None)
        self.send(
            f'zprobe.tz.txt="{z:.3f}"'
            if active and z is not None
            else 'zprobe.tz.txt="-"'
        )
        hint = "Lower until paper drags" if active else "Start homes and probes"
        self.send(f'zprobe.thint.txt="{hint}"')
        for i in range(len(ZPROBE_STEPS)):
            self.send(f"zprobe.bs{i + 1}.bco={BLUE if i == self.zprobe_step else TILE}")

    def on_zprobe(self, value: int) -> bool:
        if value == 0:
            if self.probing():
                self.gcode("ABORT")
            self.send("page calib")
            return True
        if value == 1:
            if not self.busy():
                self.gcode(homed_script("PROBE_CALIBRATE"))
        elif 7 <= value <= 9:
            self.zprobe_step = value - 7
        elif value in (10, 11):
            if self.probing():
                step = ZPROBE_STEPS[self.zprobe_step]
                self.gcode(f"TESTZ Z={step if value == 10 else -step:+g}")
        elif value == 12:
            if self.probing():
                self.gcode("ACCEPT", then=lambda: self.save_config("Save Z offset?"))
        elif value == 13:
            if self.probing():
                self.gcode("ABORT")
        else:
            return False
        if self.page == ZPROBE_PAGE:
            self.show_zprobe()
        return True

    # Винты стола

    def corner(self, name: str, index: int) -> int:
        lowered = name.lower()
        for i, corner in enumerate(CORNERS):
            if all(word in lowered for word in corner.split()):
                return i
        return index % len(CORNERS)

    def show_screws(self) -> None:
        results = self.get("screws_tilt_adjust", "results", {}) or {}
        cells = [(name, TILE) for name in CORNERS]
        for index, (key, result) in enumerate(sorted(results.items())):
            name = result.get("name", key)
            if result.get("is_base"):
                text, color = f"{name}\\rbase", GREEN
            else:
                adjust = f"{result.get('sign', '')} {result.get('adjust', '')}".strip()
                minutes = turn_minutes(adjust)
                if minutes <= self.config.screws_ok_minutes:
                    color = GREEN
                elif minutes <= self.config.screws_warn_minutes:
                    color = AMBER
                else:
                    color = RED
                text = f"{name}\\r{adjust}"
            cells[self.corner(name, index)] = (text, color)
        for i, (text, color) in enumerate(cells):
            self.send(f'screws.ts{i + 1}.txt="{text}"')
            self.send(f"screws.ts{i + 1}.bco={color}")
        manual = int(self.screws_manual)
        for name in ("badj", "bacc", "babort"):
            self.send(f"vis {name},{manual}")
        if self.screws_manual and self.bed_screws:
            screw = self.bed_screws[self.screw_index % len(self.bed_screws)]
            state = f"Adjust {screw}: turn, then Adjusted or Accept"
        else:
            state = "Wait 5 s after turning before Measure"
        self.send(f'screws.tstate.txt="{state}"')
        hint = "" if self.has_screws_tilt else INCLUDE_HINT
        self.send(f'screws.thint.txt="{hint}"')

    def next_screw(self, adjusted: bool) -> None:
        self.screws_adjusted |= adjusted
        self.screw_index += 1
        if self.screw_index >= len(self.bed_screws):
            # Klipper повторяет проход, если что-то подкрутили; все Accept — конец
            self.screw_index = 0
            if not self.screws_adjusted:
                self.screws_manual = False
            self.screws_adjusted = False

    def on_screws(self, value: int) -> bool:
        if value == 0:
            if self.screws_manual:
                self.gcode("ABORT")
                self.screws_manual = False
            self.send("page calib")
            return True
        if value == 1:
            if not self.has_screws_tilt:
                self.send(f'screws.thint.txt="{INCLUDE_HINT}"')
                return True
            if not self.busy():
                self.wait("Measuring screws...")
                self.gcode(
                    homed_script("SCREWS_TILT_CALCULATE"),
                    then=lambda: self.send("page screws"),
                )
            return True
        if value == 2:
            if self.busy() or not self.bed_screws:
                return True
            self.gcode(homed_script("BED_SCREWS_ADJUST"))
            self.screws_manual, self.screw_index, self.screws_adjusted = True, 0, False
        elif value in (3, 4) and self.screws_manual:
            self.gcode("ADJUSTED" if value == 3 else "ACCEPT")
            self.next_screw(value == 3)
        elif value == 5 and self.screws_manual:
            self.gcode("ABORT")
            self.screws_manual = False
        elif value not in (3, 4, 5):
            return False
        if self.page == SCREWS_PAGE:
            self.show_screws()
        return True

    # PID

    def pid_target(self) -> int:
        return self.pid_targets.setdefault(
            self.pid_heater, PID_DEFAULTS[self.pid_heater]
        )

    def show_pid(self) -> None:
        self.send(f"pid.b1.bco={BLUE if self.pid_heater == NOZZLE else TILE}")
        self.send(f"pid.b2.bco={BLUE if self.pid_heater == BED else TILE}")
        self.send(f'pid.ttarget.txt="{self.pid_target()}"')
        heater = self.pid_heater
        self.send(
            f'pid.tcur.txt="now {self.temperature(heater)}° » {self.target(heater)}"'
        )
        if self.pid_running:
            hint = "Calibrating, stay clear"
        elif self.pid_done:
            hint = "Done. Save keeps new PID"
        else:
            hint = ""
        self.send(f'pid.thint.txt="{hint}"')
        self.send(f"vis bsave,{int(self.pid_done and not self.pid_running)}")

    def on_gcode_error(self, error: str) -> None:
        self.pid_running = False  # PID_CALIBRATE прервался ошибкой
        super().on_gcode_error(error)

    def pid_finished(self) -> None:
        self.pid_running, self.pid_done = False, True
        if self.page == PID_PAGE:
            self.show_pid()

    def on_pid(self, value: int) -> bool:
        if value == 0:
            self.send("page calib")
            return True
        if value in (1, 2):
            self.pid_heater = NOZZLE if value == 1 else BED
        elif value in (10, 11):
            delta = PID_STEP if value == 10 else -PID_STEP
            limit = self.max_temp[self.pid_heater]
            self.pid_targets[self.pid_heater] = int(
                clamp(self.pid_target() + delta, 0, limit)
            )
        elif value == 3:
            if self.pid_running or self.busy():
                return True
            self.pid_running, self.pid_done = True, False
            self.gcode(
                f"PID_CALIBRATE HEATER={self.pid_heater} TARGET={self.pid_target()}",
                then=self.pid_finished,
            )
        elif value == 4:
            if self.pid_done and not self.busy():
                self.save_config("Save PID?")
                return True
        else:
            return False
        if self.page == PID_PAGE:
            self.show_pid()
        return True
