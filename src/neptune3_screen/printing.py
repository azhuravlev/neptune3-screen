"""Печать: смена состояния, страница печати, превью, пауза, отмена, запуск файла."""

import asyncio
from pathlib import Path

from .core import AMBER, BED, BLUE, GREEN, NOZZLE, RED, Core, Handler, display_name
from .files import read_preview
from .thumbs import thumbnail

THUMB_BACKGROUND = (24, 28, 37)  # плитка превью
PREVIEW_SIZE, PREVIEW_COLORS = 160, 1024
TEXT_CHUNK = 512  # символов ColPic в одной команде, как у KlipperLCD

KEY_STOP_PRINT = 0x1008
KEY_PAUSE_PRINT = 0x100A
KEY_RESUME_PRINT = 0x100C
KEY_FILAMENT_CHECK = 0x105E
KEY_PRINT_FILE = 0x2198


def print_time(seconds: float) -> str:
    minutes = int(seconds) // 60
    return f"{minutes // 60} h {minutes % 60} min"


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


class Printing(Core):
    def register(self) -> dict[int, Handler]:
        return {
            KEY_STOP_PRINT: self.on_stop,
            KEY_PAUSE_PRINT: self.on_pause,
            KEY_RESUME_PRINT: self.on_resume,
            KEY_FILAMENT_CHECK: self.on_filament_check,
            KEY_PRINT_FILE: self.on_print_file,
        }

    def progress(self) -> int:
        return int(self.get("virtual_sdcard", "progress") * 100)

    def remaining(self) -> float:
        """Остаток печати в секундах по прогрессу."""
        progress = self.get("virtual_sdcard", "progress")
        duration = self.get("print_stats", "print_duration")
        if progress <= 0:
            return 0.0
        return max(duration / progress - duration, 0.0)

    def heating(self, heater: str) -> bool:
        return self.target(heater) > self.temperature(heater) + 3

    def status_line(self) -> tuple[str, int]:
        """Текст и цвет строки состояния; M117 заменяет текст, цвет остаётся."""
        state = self.print_state()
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

    def show_print_start(self) -> None:
        name = display_name(self.get("print_stats", "filename", ""))
        self.send(f'printpause.t0.txt="{name}"')
        self.send("restFlag1=0")
        self.send("restFlag2=1")
        self.send("dim=multiset.h0.val")
        self.send("page printpause")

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

    def on_print_file(self, value: int) -> bool:
        if value != 1:
            return False
        if self.selected:
            self.start_print(self.selected)
        return True
