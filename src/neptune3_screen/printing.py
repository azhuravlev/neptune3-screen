"""Печать: смена состояния, страница печати, превью, пауза, отмена, запуск файла."""

import asyncio
import logging
import math
import os
from datetime import timedelta
from pathlib import Path

from .core import (
    ACTIVE_PRINT,
    AMBER,
    BED,
    BLUE,
    GREEN,
    NOZZLE,
    RED,
    Handler,
    display_name,
)
from .dialog import Button, Dialog
from .files import read_preview
from .moonraker import MoonrakerError
from .thumbs import thumbnail

log = logging.getLogger(__name__)

PRINT_PAGE, SAVER_PAGE, FINISH_PAGE = 19, 23, 24
SAVER_INTERVAL = 10.0  # с между обновлениями заставки
THUMB_BACKGROUND = (20, 23, 28)  # фон страниц n3s-3 под миниатюрой 160
PREVIEW_SIZE, PREVIEW_COLORS = 160, 1024
TEXT_CHUNK = 512  # символов ColPic в одной команде, как у KlipperLCD
LAYER_HOLD = 2.0  # с: больший слой по Z принимается, если держится столько
PAUSE_ICON, RESUME_ICON = 209, 210

KEY_STOP_PRINT = 0x1008
KEY_PAUSE_PRINT = 0x100A
KEY_RESUME_PRINT = 0x100C
KEY_FILAMENT_CHECK = 0x105E
KEY_PRINT_PAGE = 0x5002
TUNE_TILES = {3: "z", 5: "nozzle", 6: "speed"}  # плитка printpause -> величина tune


def duration_text(seconds: float) -> str:
    """42m, 3h 0m."""
    minutes = int(seconds) // 60
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"


def png_colpic(
    path: Path,
    size: int,
    colors: int,
    background: tuple[int, int, int] = THUMB_BACKGROUND,
) -> str | None:
    """ColPic из PNG-миниатюры Orca; кэш по mtime, считать в потоке."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    return thumbnail(path, mtime, size, background, colors)


def hours_minutes(seconds: float) -> str:
    minutes = int(seconds) // 60
    return f"{minutes // 60}:{minutes % 60:02d}"


class Printing(Dialog):
    def register(self) -> dict[int, Handler]:
        return {
            KEY_STOP_PRINT: self.on_stop,
            KEY_PAUSE_PRINT: self.on_pause,
            KEY_RESUME_PRINT: self.on_resume,
            KEY_FILAMENT_CHECK: self.on_filament_check,
            KEY_PRINT_PAGE: self.on_print_page,
        }

    saver_at = float("-inf")  # когда заставка последний раз получила поля

    def pages(self) -> dict:
        return {
            PRINT_PAGE: self.show_print_page,
            SAVER_PAGE: self.show_saver,
            FINISH_PAGE: self.show_finish_fields,
        }

    def progress(self) -> int:
        return int(self.get("virtual_sdcard", "progress") * 100)

    def remaining(self) -> float:
        """Остаток в секундах: по оценке слайсера, а без неё — по прогрессу."""
        progress = self.get("virtual_sdcard", "progress")
        duration = self.get("print_stats", "print_duration")
        estimated = self.print_meta.get("estimated_time") or 0
        if estimated:
            # печать дольше оценки: остаток пропорционально непройденной части файла
            left = estimated - duration
            return left if left > 0 else estimated * (1 - progress)
        if progress <= 0:
            return 0.0
        return max(duration / progress - duration, 0.0)

    # Слой: print_stats.info, а без него по Z, как во Fluidd (getPrintLayer)

    def total_layers(self) -> int:
        info = self.get("print_stats", "info", {}) or {}
        return int(info.get("total_layer") or self.print_meta.get("layer_count") or 0)

    def layer_by_z(self) -> int:
        height = self.print_meta.get("layer_height") or 0
        first = self.print_meta.get("first_layer_height") or height
        z = self.get("gcode_move", "gcode_position", [0.0, 0.0, 0.0])[2]
        # print_duration идёт с первой экструзии: стартовый G-код с подъёмом
        # сопла (Z 10 при прогреве) иначе дал бы последний слой, а он не убывает
        printing = self.get("print_stats", "print_duration", 0) > 0
        if not height or z <= 0 or not printing:
            return 0
        layer = max(math.ceil((z - first) / height - 1e-4) + 1, 1)
        total = self.total_layers()
        return min(layer, total) if total else layer

    def update_layer(self) -> None:
        """Слой по Z растёт, только если держится LAYER_HOLD: z-hop его не сдвигает."""
        info = self.get("print_stats", "info", {}) or {}
        if info.get("current_layer"):
            self.layer = int(info["current_layer"])
            self.check_pause_layer()
            return
        layer = self.layer_by_z()
        if layer <= self.layer:
            self.layer_seen = None
            return
        now = self.clock()
        if self.layer_seen is None or self.layer_seen[0] != layer:
            self.layer_seen = (layer, now)
        elif now - self.layer_seen[1] >= LAYER_HOLD:
            self.layer, self.layer_seen = layer, None
            self.check_pause_layer()

    def check_pause_layer(self) -> None:
        """Пауза на слое: PAUSE один раз при первом достижении слоя."""
        if self.pause_layer and self.layer >= self.pause_layer:
            log.info("pause at layer %d", self.pause_layer)
            self.pause_layer = 0
            self.gcode("PAUSE")

    def on_number(self, text: str) -> None:
        """Номер слоя для паузы с kbd_num; принимается только больше текущего."""
        try:
            layer = int(text.strip())
        except ValueError:
            log.info("pause at layer: not a number %r", text)
            return
        if self.print_state() in ("printing", "paused") and layer > self.layer:
            self.pause_layer = layer

    def layer_text(self) -> str:
        total = self.total_layers()
        if total:
            return f"layer {self.layer or '-'}/{total}"
        return f"layer {self.layer}" if self.layer else ""

    def heating(self, heater: str) -> bool:
        return self.target(heater) > self.temperature(heater) + 3

    def status_line(self) -> tuple[str, int]:
        """Текст и цвет строки состояния; M117 заменяет текст, цвет остаётся."""
        state = self.print_state()
        if self.alert:
            return self.alert.replace('"', "'"), RED
        if self.get("webhooks", "state", "ready") != "ready":
            text, color = "Error", RED
        elif state == "printing":
            text = f"Printing {self.progress()}% · {hours_minutes(self.remaining())}"
            color = BLUE
        elif state == "paused":
            text, color = "Paused", AMBER
        elif self.heating(NOZZLE) or self.heating(BED):
            text, color = "Heating", AMBER
        else:
            text, color = "Ready", GREEN
        message = self.get("display_status", "message", "") or ""
        return (message or text).replace('"', "'"), color

    def on_print_state(self, old: str, new: str) -> None:
        if new not in ("printing", "paused"):
            self.pause_layer = 0  # пауза на слое живёт до конца печати
        if new == "printing" and old != "paused":
            self.show_print_start()
        elif new == "paused":
            self.send("page printpause")
        elif new == "complete":
            self.show_print_finish()
        elif new in ("cancelled", "error"):
            self.send("page main")

    def show_print_start(self) -> None:
        """Новая печать: сбросить слой, взять метаданные, миниатюру и открыть printpause."""
        filename = self.get("print_stats", "filename", "")
        self.layer, self.layer_seen, self.print_meta = 0, None, {}
        self.pause_layer = 0
        self.send(f'printpause.t0.txt="{display_name(filename)}"')
        self.send("dim=multiset.h0.val")
        self.send("page printpause")
        if filename:
            self.spawn(self.load_meta(filename))
            self.spawn(self.preview(self.gcodes_dir / filename))

    async def metadata(self, name: str, modified: float | None = None) -> dict:
        """Метаданные Moonraker с кэшем; другое время изменения — запрос заново."""
        cached = self.file_meta.get(name)
        if cached is not None and (
            modified is None or cached.get("modified") == modified
        ):
            return cached
        if self.moonraker is None:
            return {}
        try:
            meta = await self.moonraker.metadata(name)
        except MoonrakerError as e:
            log.info("metadata of %s: %s", name, e)
            return {}
        self.file_meta[name] = meta
        return meta

    def thumb_file(self, name: str, meta: dict, size: int | None) -> Path | None:
        """PNG из `.thumbs`: наименьшая не меньше size, без size — наибольшая."""
        thumbs = [t for t in meta.get("thumbnails") or [] if t.get("relative_path")]
        if not thumbs:
            return None
        area = lambda t: t.get("width", 0) * t.get("height", 0)
        big = [
            t
            for t in thumbs
            if size and min(t.get("width", 0), t.get("height", 0)) >= size
        ]
        best = min(big, key=area) if big else max(thumbs, key=area)
        return self.gcodes_dir / os.path.dirname(name) / best["relative_path"]

    async def load_meta(self, filename: str) -> None:
        meta = await self.metadata(filename)
        if meta and self.get("print_stats", "filename", "") == filename:
            self.print_meta = meta

    def show_print_page(self) -> None:
        if self.print_state() not in ("printing", "paused"):
            return
        text, color = self.status_line()
        self.send(f'printpause.tstatus.txt="{text}"')
        self.send(f"printpause.tstatus.bco={color}")
        name = display_name(self.get("print_stats", "filename", ""))
        self.send(f'printpause.t0.txt="{name}"')
        self.send(f"printpause.printprocess.val={self.progress()}")
        self.send(f'printpause.printvalue.txt="{self.progress()}%"')
        left = self.remaining()
        until = (self.now() + timedelta(seconds=left)).strftime("%H:%M")
        self.send(
            f'printpause.printtime.txt="left {hours_minutes(left)} · until {until}"'
        )
        z = self.get("gcode_move", "gcode_position", [0.0, 0.0, 0.0])[2]
        parts = [p for p in (self.layer_text(), f"Z {z:.1f}") if p]
        self.send(f'printpause.tlayer.txt="{" · ".join(parts)}"')
        for heater, field in ((NOZZLE, "nozzletemp"), (BED, "bedtemp")):
            temps = f"{self.temperature(heater)}/{self.target(heater)}"
            self.send(f'printpause.{field}.txt="{temps} "')
        speed = round(self.get("gcode_move", "speed_factor", 1.0) * 100)
        flow = round(self.get("gcode_move", "extrude_factor", 1.0) * 100)
        self.send(f'printpause.tspeed.txt="S {speed}% \\rF {flow}% "')
        fan = round(self.get("fan", "speed") * 100)
        self.send(f'printpause.tfan.txt="{fan}% "')
        paused = self.print_state() == "paused"
        self.send(f"printpause.p0.pic={RESUME_ICON if paused else PAUSE_ICON}")
        self.send(f'printpause.tpause.txt="{"Resume" if paused else "Pause"}"')
        mark = f"L{self.pause_layer}" if self.pause_layer else ""
        self.send(f'printpause.tpal.txt="{mark}"')

    def show_finish_fields(self) -> None:
        name = display_name(self.get("print_stats", "filename", ""))
        duration = duration_text(self.get("print_stats", "print_duration"))
        self.send(f'printfinish.t0.txt="{name}"')
        self.send(f'printfinish.t4.txt="{duration}"')

    def show_print_finish(self) -> None:
        self.show_finish_fields()
        self.send("page printfinish")

    def show_saver(self) -> None:
        """Заставка: раз в SAVER_INTERVAL и сразу при показе; миниатюру экран берёт из va1."""
        now = self.clock()
        if not self.page_fresh and now - self.saver_at < SAVER_INTERVAL:
            return
        self.saver_at = now
        until = (self.now() + timedelta(seconds=self.remaining())).strftime("%H:%M")
        self.send(f'saver.tpct.txt="{self.progress()}%"')
        self.send(f'saver.tuntil.txt="until {until}"')
        self.send(f'saver.tlayer.txt="{self.layer_text()}"')

    # Print again: последний напечатанный файл

    def last_file(self) -> str:
        """Последний напечатанный файл, если он ещё есть."""
        name = self.get("print_stats", "filename", "") or ""
        return name if name and (self.gcodes_dir / name).is_file() else ""

    def open_last_file(self) -> None:
        """askprint для последнего файла; открывает раздел файлов (Library)."""

    def on_print_page(self, value: int) -> bool:
        if value in (1, 12):  # ⌂ на странице печати, Home на printfinish
            self.send("page main")
        elif value == 2:
            self.pause_resume()
        elif value in TUNE_TILES:
            self.tune_select = TUNE_TILES[value]
            self.send("page tune")
        elif value == 4:
            self.ask_stop()
        elif value == 7:
            self.toggle_light()
        elif value == 8:
            self.emergency_stop()
        elif value == 9:
            self.send("page objects")
        elif value == 10:
            self.pause_at_layer()
        elif value == 11:
            self.open_last_file()
        else:
            return False
        return True

    def pause_resume(self) -> None:
        """Пауза и продолжение без подтверждения: пауза обратима."""
        state = self.print_state()
        if state == "printing":
            self.gcode("PAUSE")
        elif state == "paused":
            if not self.filament_present():
                self.send("page nofilament")
                return
            self.gcode("RESUME")

    def ask_stop(self) -> None:
        if self.print_state() not in ACTIVE_PRINT:
            return
        self.ask(
            "Stop print?",
            "The print will be cancelled and cannot be resumed.",
            [Button("Stop", RED, lambda: self.gcode("CANCEL_PRINT")), Button("Cancel")],
        )

    def pause_at_layer(self) -> None:
        """Повторное нажатие снимает паузу; иначе номер слоя с kbd_num (режим 1)."""
        if self.pause_layer:
            self.pause_layer = 0
            self.send('printpause.tpal.txt=""')
            return
        self.send("kbd_num.mode.val=1")
        self.send("page kbd_num")

    # Миниатюра в глобальной printpause.va1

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

    async def preview_colpic(self, path: Path) -> str | None:
        """ColPic 160: PNG из метаданных Moonraker, `;simage:`, PNG в заголовке G-кода."""
        try:
            name = str(path.relative_to(self.gcodes_dir))
        except ValueError:
            name = path.name
        thumb = self.thumb_file(name, await self.metadata(name), None)
        if thumb is not None:
            text = await asyncio.to_thread(
                png_colpic, thumb, PREVIEW_SIZE, PREVIEW_COLORS
            )
            if text:
                return text
        return "".join(read_preview(path)) or await asyncio.to_thread(
            png_colpic, path, PREVIEW_SIZE, PREVIEW_COLORS
        )

    async def load_preview(self, path: Path) -> bool:
        """Миниатюра файла в глобальной printpause.va1; та же миниатюра повторно не шлётся."""
        async with self.preview_lock:
            if path != self.preview_path:
                text = await self.preview_colpic(path)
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

    # Действия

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

    def on_filament_check(self, value: int) -> bool:
        if value == 1:
            if not self.filament_present():
                self.send("page nofilament")
        elif value != 2:
            return False
        return True
