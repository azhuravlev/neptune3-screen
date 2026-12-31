"""Главная n3s-3: строка состояния, плитки температур, последний файл, разделы, макросы."""

import asyncio

from .core import ACTIVE_PRINT, AMBER, BED, NOZZLE, TEXT, TILE, Handler, display_name
from .printing import Printing, png_colpic

MAIN_PAGE = 1
KEY_MAIN = 0x5001
SECTIONS = {4: "files", 5: "prepare", 6: "macro", 7: "set", 14: "calib"}
FAVORITES = 4
LIST_SIZE, LIST_COLORS = 52, 128
TILE_RGB = (40, 46, 56)


class Dashboard(Printing):
    main_thumb = ""  # чья миниатюра лежит в main.thv; после старта экрана пусто

    def register(self) -> dict[int, Handler]:
        return {KEY_MAIN: self.on_main}

    def pages(self) -> dict:
        return {MAIN_PAGE: self.show_main}

    def favorites(self) -> list[str]:
        """Макросы из favorite_macros, которые есть в Klipper; без настройки — первые без `_`."""
        wanted = self.config.favorite_macros
        if wanted is None:
            return self.macros[:FAVORITES]
        return [m for m in wanted if m in self.all_macros][:FAVORITES]

    def last_file(self) -> str:
        """Последний напечатанный файл, если он ещё есть."""
        name = self.get("print_stats", "filename", "") or ""
        return name if name and (self.gcodes_dir / name).is_file() else ""

    def light_on(self) -> bool:
        data = self.get(self.light, "color_data", [])
        return any(v > 0 for color in data for v in color)

    def show_main(self) -> None:
        text, color = self.status_line()
        self.send(f'main.tstatus.txt="{text}"')
        self.send(f"main.tstatus.bco={color}")
        for heater, tile in ((NOZZLE, "noz"), (BED, "bed")):
            self.send(f'main.t{tile}.txt="{self.temperature(heater)}°"')
            self.send(f'main.t{tile}t.txt="» {self.target(heater)}"')
            border = AMBER if self.heating(heater) else TILE
            self.send(f"main.b{tile}.borderc={border}")
        favorites = self.favorites()
        for i in range(FAVORITES):
            label = favorites[i].replace("_", " ") if i < len(favorites) else ""
            self.send(f'main.fav{i}.txt="{label}"')
        self.send(f"main.tlight.pco={AMBER if self.light_on() else TEXT}")
        last = self.last_file()
        self.send(f'main.tlast.txt="{display_name(last) if last else ""}"')
        if last != self.main_thumb:
            self.main_thumb = last
            self.spawn(self.main_thumbnail(last))

    async def main_thumbnail(self, name: str) -> None:
        """ColPic последнего файла в глобальную main.thv; главная рисует его при показе."""
        text = None
        if name:
            path = self.gcodes_dir / name
            text = await asyncio.to_thread(
                png_colpic, path, LIST_SIZE, LIST_COLORS, TILE_RGB
            )
        await self.send_text("main.thv.txt", text or "")
        if self.page == MAIN_PAGE:
            self.show_picture("main.cpl", "main.thv.txt", bool(text))

    def toggle_light(self) -> None:
        level = int(not self.light_on())
        self.gcode(
            f"SET_LED LED={self.light_name} RED={level} GREEN={level} "
            # SYNC=0: не ждать очереди движений, иначе свет переключается с задержкой
            f"BLUE={level} WHITE={level} SYNC=0"
        )
        self.status.setdefault(self.light, {})["color_data"] = [[level] * 4]
        self.send(f"main.tlight.pco={AMBER if level else TEXT}")

    def open_last_file(self) -> None:
        last = self.last_file()
        if not last:
            return
        self.selected = last
        self.send(f'askprint.t0.txt="{display_name(last)}"')
        self.send("page askprint")
        self.spawn(self.askprint_preview(self.gcodes_dir / last))

    def on_main(self, value: int) -> bool:
        active = self.print_state() in ACTIVE_PRINT
        favorites = self.favorites()
        if value == 1:
            if active:
                self.show_print_data()
                self.send("page printpause")
        elif value in (2, 3):
            self.send("page pretemp")
        elif value in SECTIONS:
            self.send(f"page {SECTIONS[value]}")
        elif value == 8:
            self.open_last_file()
        elif value == 9:
            self.gcode("G28")
        elif value == 10:
            if not active:  # моторы во время печати не отключаем
                self.gcode("M84")
        elif value == 11:
            self.toggle_light()
        elif 20 <= value < 20 + FAVORITES:
            if value - 20 < len(favorites):
                self.gcode(favorites[value - 20])
        else:
            return False
        return True
