"""Главная n3s-3: строка состояния, температуры, последний файл, разделы, макросы."""

import asyncio

from .core import (
    ACTIVE_PRINT,
    AMBER,
    BED,
    NOZZLE,
    TEXT,
    TILE,
    Handler,
    display_name,
    truncate,
)
from .library import Library
from .printing import png_colpic

MAIN_PAGE = 1
KEY_MAIN = 0x5001
SECTIONS = {4: "files", 5: "prepare", 7: "set", 14: "calib"}
FAVORITES = 4
FAV_CHARS = 8  # столько символов 16 px влезает в кнопку макроса без переноса
LIST_SIZE, LIST_COLORS = 52, 128
TILE_RGB = (40, 46, 56)


class Dashboard(Library):
    main_thumb = ""  # чья миниатюра лежит в main.thv; после старта экрана пусто

    def register(self) -> dict[int, Handler]:
        return {KEY_MAIN: self.on_main}

    def pages(self) -> dict:
        return {MAIN_PAGE: self.show_main}

    def favorites(self) -> list[str]:
        """Макросы из favorite_macros, которые есть в Klipper.

        Без настройки — первые макросы без `_`.
        """
        wanted = self.config.favorite_macros
        if wanted is None:
            return self.macros[:FAVORITES]
        return [m for m in wanted if m in self.all_macros][:FAVORITES]

    def show_main(self) -> None:
        text, color = self.status_line()
        self.send(f'main.tstatus.txt="{text}"')
        self.send(f"main.tstatus.bco={color}")
        for heater, tile in ((NOZZLE, "noz"), (BED, "bed")):
            self.send(f'main.t{tile}.txt="{self.temperature(heater)}°"')
            self.send(f'main.t{tile}t.txt="» {self.target(heater)}"')
            border = AMBER if self.heating(heater) else TILE
            self.send(f"main.b{tile}.borderc={border}")
        self.send(f"main.tlight.pco={AMBER if self.light_on() else TEXT}")
        self.send(f"main.pjrnl.pic={self.journal_icon()}")
        if self.page_fresh:  # макросы и последний файл за время показа не меняются
            self.show_favorites()
            self.show_last_file()

    def show_favorites(self) -> None:
        favorites = self.favorites()
        for i in range(FAVORITES):
            name = favorites[i] if i < len(favorites) else ""
            pic = self.config.macro_icons.get(name)
            label = "" if pic else truncate(name.replace("_", " "), FAV_CHARS)
            self.send(f'main.fav{i}.txt="{label}"')
            if pic:
                self.send(f"main.pfav{i}.pic={pic}")
            self.send(f"vis pfav{i},{int(bool(pic))}")

    def show_last_file(self) -> None:
        last = self.last_file()
        self.send(f'main.tlast.txt="{display_name(last) if last else ""}"')
        if last != self.main_thumb:
            self.main_thumb = last
            self.spawn(self.main_thumbnail(last))

    async def main_thumbnail(self, name: str) -> None:
        """ColPic последнего файла в глобальную main.thv.

        Главная рисует его при показе.
        """
        text = None
        if name:
            path = self.gcodes_dir / name
            text = await asyncio.to_thread(
                png_colpic, path, LIST_SIZE, LIST_COLORS, TILE_RGB
            )
        await self.send_text("main.thv.txt", text or "")
        if self.page == MAIN_PAGE:
            self.show_picture("main.cpl", "main.thv.txt", bool(text))

    def on_main(self, value: int) -> bool:
        active = self.print_state() in ACTIVE_PRINT
        favorites = self.favorites()
        if value == 1:
            if active:  # данные шлём, когда страница сообщит о показе
                self.send("page printpause")
        elif value in (2, 3):
            self.send("page pretemp")
        elif value in SECTIONS:
            self.send(f"page {SECTIONS[value]}")
        elif value == 6:
            self.open_macros("main")
        elif value == 8:
            self.open_last_file()
        elif value == 9:
            self.gcode("G28")
        elif value == 10:
            if not active:  # моторы во время печати не отключаем
                self.gcode("M84")
        elif value == 11:
            self.toggle_light()
            self.send(f"main.tlight.pco={AMBER if self.light_on() else TEXT}")
        elif value == 12:
            self.emergency_stop()
        elif value == 13:
            self.send("page journal")
        elif 20 <= value < 20 + FAVORITES:
            if value - 20 < len(favorites):
                self.gcode(favorites[value - 20])
        else:
            return False
        return True
