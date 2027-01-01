"""Файлы, askprint и история: каталог G-кодов хоста, по 5 строк на странице экрана."""

import asyncio
import logging
import os
from datetime import datetime
from pathlib import Path

from .core import ACTIVE_PRINT, CAPTION, GREEN, RED, Handler, display_name
from .printing import Printing, duration_text, png_colpic

log = logging.getLogger(__name__)

FILES_PAGE, ASKPRINT_PAGE, HISTORY_PAGE = 2, 18, 56
KEY_FILES = 0x5003
KEY_PRINT_FILE = 0x2198  # askprint: 1 Print, 0x0A Cancel
ROWS = 5
LIST_SIZE, LIST_COLORS = 52, 128
TILE_RGB = (40, 46, 56)
GCODE_SUFFIXES = (".gcode", ".g", ".gco")
HISTORY_LIMIT = 10
STATUS_COLORS = {"completed": GREEN, "cancelled": RED, "error": RED}
# print_stats.state в конце печати -> статус задания в истории
JOB_STATUS = {"complete": "completed", "cancelled": "cancelled", "error": "error"}


def file_info(meta: dict, modified: float | None = None) -> str:
    """`42m · 12 g · 31 Dec` из метаданных; чего нет — пропускается."""
    parts = []
    if meta.get("estimated_time"):
        parts.append(duration_text(meta["estimated_time"]))
    if meta.get("filament_weight_total"):
        parts.append(f"{round(meta['filament_weight_total'])} g")
    modified = modified if modified is not None else meta.get("modified")
    if modified:
        parts.append(datetime.fromtimestamp(modified).strftime("%-d %b"))
    return " · ".join(parts)


def list_gcodes(folder: Path) -> list[dict]:
    """G-код в корне каталога, новые первыми: path, modified."""
    try:
        with os.scandir(folder) as entries:
            found = [
                {"path": e.name, "modified": e.stat().st_mtime}
                for e in entries
                if e.is_file() and e.name.lower().endswith(GCODE_SUFFIXES)
            ]
    except OSError as e:
        log.info("files: %s", e)
        return []
    return sorted(found, key=lambda f: f["modified"], reverse=True)


def page_count(total: int) -> int:
    return (total + ROWS - 1) // ROWS


class Library(Printing):
    files: list[dict] = []  # noqa: RUF012 — заменяется целиком при загрузке
    files_top = 0
    history_top = 0
    askprint_back = "files"
    list_gen = 0  # номер отрисовки: устаревшая задача миниатюр останавливается

    def register(self) -> dict[int, Handler]:
        return {KEY_FILES: self.on_files, KEY_PRINT_FILE: self.on_askprint}

    def page_keys(self) -> dict[int, Handler]:
        return {HISTORY_PAGE: self.on_history}

    def pages(self) -> dict:
        return {
            FILES_PAGE: self.show_files,
            ASKPRINT_PAGE: self.show_askprint,
            HISTORY_PAGE: self.show_history,
        }

    # Список файлов

    def show_files(self) -> None:
        if self.page_fresh:  # список берём при показе страницы, не каждые 2 с
            self.spawn(self.load_files())

    async def load_files(self) -> None:
        self.files = await asyncio.to_thread(list_gcodes, self.gcodes_dir)
        self.files_top = min(
            self.files_top, max(page_count(len(self.files)) - 1, 0) * ROWS
        )
        await self.render_files()

    async def render_files(self) -> None:
        self.list_gen += 1
        gen = self.list_gen
        shown = self.files[self.files_top : self.files_top + ROWS]
        if not shown:
            self.render_rows(FILES_PAGE, ["No files"])
            return
        metas = await asyncio.gather(*(self.metadata(f["path"]) for f in shown))
        if gen != self.list_gen or self.page != FILES_PAGE:
            return
        for i in range(ROWS):
            if i < len(shown):
                name = display_name(shown[i]["path"])
                info = file_info(metas[i], shown[i].get("modified"))
            else:
                name = info = ""
            self.send(f'files.tn{i}.txt="{name}"')
            self.send(f'files.ti{i}.txt="{info}"')
        pages = page_count(len(self.files))
        self.send(f'files.tpage.txt="{self.files_top // ROWS + 1}/{pages}"')
        # миниатюры после текста строк и только для показанной страницы
        for i in range(ROWS):
            text = None
            if i < len(shown):
                text = await asyncio.to_thread(
                    png_colpic,
                    self.gcodes_dir / shown[i]["path"],
                    LIST_SIZE,
                    LIST_COLORS,
                    TILE_RGB,
                )
            if gen != self.list_gen or self.page != FILES_PAGE:
                return
            if text:
                await self.send_text("files.thv.txt", text)
            self.show_picture(f"files.th{i}", "files.thv.txt", bool(text))

    def render_rows(self, page: int, first: list[str]) -> None:
        """Список без данных: сообщение в первой строке, остальное пусто."""
        self.list_gen += 1
        if page == FILES_PAGE:
            for i in range(ROWS):
                self.send(f'files.tn{i}.txt="{first[0] if i == 0 else ""}"')
                self.send(f'files.ti{i}.txt=""')
                self.show_picture(f"files.th{i}", "files.thv.txt", False)
            self.send('files.tpage.txt=""')
        else:
            for i in range(1, ROWS + 1):
                self.send(f'history.tn{i}.txt="{first[0] if i == 1 else ""}"')
                self.send(f'history.ts{i}.txt=""')
                self.send(f'history.ti{i}.txt=""')
            self.send('history.tpage.txt=""')

    def scroll(self, top: int, total: int, down: bool) -> int:
        if down:
            return top + ROWS if top + ROWS < total else top
        return max(top - ROWS, 0)

    def on_files(self, value: int) -> bool:
        if value == 1:
            self.send("page main")
        elif value in (2, 3):
            top = self.scroll(self.files_top, len(self.files), value == 3)
            if top != self.files_top:
                self.files_top = top
                self.spawn(self.render_files())
        elif 10 <= value < 10 + ROWS:
            n = self.files_top + value - 10
            if n < len(self.files):
                self.open_askprint(self.files[n]["path"])
        elif value == 15:
            self.send("page history")
        else:
            return False
        return True

    # askprint

    def last_file(self) -> str:
        """Print again: первое задание истории, а без истории — print_stats.filename."""
        if not self.history:
            return super().last_file()
        name = self.history[0].get("filename", "")
        return name if name and (self.gcodes_dir / name).is_file() else ""

    def open_last_file(self) -> None:
        last = self.last_file()
        if last:
            self.open_askprint(last)

    def open_askprint(self, name: str) -> None:
        self.selected = name
        self.askprint_back = {FILES_PAGE: "files", HISTORY_PAGE: "history"}.get(
            self.page or 0, "main"
        )
        self.send(f'askprint.t0.txt="{display_name(name)}"')
        self.send('askprint.tinfo.txt=""')
        self.send("page askprint")
        self.spawn(self.askprint_preview(self.gcodes_dir / name))

    def show_askprint(self) -> None:
        if self.page_fresh and self.selected:
            self.spawn(self.askprint_info(self.selected))

    async def askprint_info(self, name: str) -> None:
        meta = await self.metadata(name)
        info = file_info(
            {k: meta.get(k) for k in ("estimated_time", "filament_weight_total")}
        )
        if self.page == ASKPRINT_PAGE and self.selected == name:
            self.send(f'askprint.tinfo.txt="{info}"')

    def on_askprint(self, value: int) -> bool:
        if value == 1:
            if self.selected:
                self.start_print(self.selected)
        elif value == 0x0A:
            self.send(f"page {self.askprint_back}")
        else:
            return False
        return True

    # История

    def on_print_state(self, old: str, new: str) -> None:
        if old in ACTIVE_PRINT and new in JOB_STATUS:
            self.add_job(JOB_STATUS[new])
        super().on_print_state(old, new)

    def add_job(self, status: str) -> None:
        """Задание в историю сервиса (новые первыми, HISTORY_LIMIT) и в файл состояния."""
        job = {
            "filename": self.get("print_stats", "filename", ""),
            "status": status,
            "print_duration": self.get("print_stats", "print_duration", 0.0),
            "end_time": self.now().timestamp(),
        }
        self.history = [job, *self.history][:HISTORY_LIMIT]
        self.save_state()

    def show_history(self) -> None:
        if self.page_fresh:  # история меняется только в конце печати
            self.history_top = 0
            self.render_history()

    def render_history(self) -> None:
        shown = self.history[self.history_top : self.history_top + ROWS]
        if not shown:
            self.render_rows(HISTORY_PAGE, ["No prints yet"])
            return
        for i in range(1, ROWS + 1):
            job = shown[i - 1] if i <= len(shown) else None
            if job is None:
                name = status = info = ""
                color = CAPTION
            else:
                name = display_name(job.get("filename", ""))
                status = job.get("status", "")
                color = STATUS_COLORS.get(status, CAPTION)
                parts = [duration_text(job.get("print_duration") or 0)]
                if job.get("end_time"):
                    parts.append(
                        datetime.fromtimestamp(job["end_time"]).strftime("%-d %b")
                    )
                info = " · ".join(parts)
            self.send(f'history.tn{i}.txt="{name}"')
            self.send(f'history.ts{i}.txt="{status}"')
            self.send(f"history.ts{i}.pco={color}")
            self.send(f'history.ti{i}.txt="{info}"')
        pages = page_count(len(self.history))
        self.send(f'history.tpage.txt="{self.history_top // ROWS + 1}/{pages}"')

    def on_history(self, value: int) -> bool:
        if value == 0:
            self.send("page files")
        elif 1 <= value <= ROWS:
            n = self.history_top + value - 1
            if n < len(self.history):
                name = self.history[n].get("filename", "")
                if name and (self.gcodes_dir / name).is_file():
                    self.open_askprint(name)
        elif value in (7, 8):
            self.history_top = self.scroll(
                self.history_top, len(self.history), value == 8
            )
            self.render_history()
        else:
            return False
        return True
