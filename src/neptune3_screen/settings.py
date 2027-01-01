"""Настройки (страница set) и About; звук, яркость и гашение экран хранит сам в EEPROM."""

import logging

from .core import RED, Handler, service_version
from .dialog import Button, Dialog
from .moonraker import MoonrakerError

log = logging.getLogger(__name__)

SET_PAGE, ABOUT_PAGE = 11, 70  # кнопки — общий адрес 0x5008
FIRMWARE = "n3s-3"


class Settings(Dialog):
    host_ip: str | None = None

    def page_keys(self) -> dict[int, Handler]:
        return {SET_PAGE: self.on_settings, ABOUT_PAGE: self.on_about}

    def pages(self) -> dict:
        return {SET_PAGE: self.show_settings, ABOUT_PAGE: self.show_about}

    def show_settings(self) -> None:
        if self.sensor not in self.status:
            state = "None"
        else:
            state = "On" if self.sensor_enabled() else "Off"
        self.send(f'set.tsensor.txt="{state}"')

    def toggle_sensor(self) -> None:
        if self.sensor not in self.status:
            return
        enable = not self.sensor_enabled()
        self.gcode(
            f"SET_FILAMENT_SENSOR SENSOR={self.sensor_name} ENABLE={int(enable)}"
        )
        self.status[self.sensor]["enabled"] = enable
        self.show_settings()

    def reset_presets(self) -> None:
        self.presets = [list(p) for p in self.default_presets]
        self.save_state()

    def save_state(self) -> None:
        """Пресеты в файл состояния; делает Prepare."""

    def on_settings(self, value: int) -> bool:
        if value == 0:
            self.send("page main")
        elif value == 1:
            self.send("page console")
        elif value == 2:
            self.send("page tempset")
        elif value == 3:
            self.toggle_sensor()
        elif value == 4:
            self.ask(
                "Reset presets?",
                "PLA, ABS, PETG, TPU and LEVEL return to their defaults.",
                [Button("Reset", RED, self.reset_presets), Button("Cancel")],
            )
        elif value == 6:
            self.send("page about")
        else:
            return False
        return True

    # About

    def show_about(self) -> None:
        self.send(f'about.tsvc.txt="Service {service_version()}"')
        self.send(f'about.tfw.txt="Screen {FIRMWARE}"')
        self.send(f'about.tklip.txt="Klipper {self.klipper_version or "?"}"')
        self.show_ip()
        if self.page_fresh and self.moonraker is not None:
            self.spawn(self.fetch_ip())

    def show_ip(self) -> None:
        ip = self.host_ip
        self.send(f'about.tip.txt="{ip or "IP unknown"}"')
        self.send(f'about.qr.txt="{f"http://{ip}/" if ip else ""}"')

    async def fetch_ip(self) -> None:
        if self.moonraker is None:
            return
        try:
            ip = await self.moonraker.ip()
        except MoonrakerError as e:
            log.info("system info: %s", e)
            return
        if ip != self.host_ip:
            self.host_ip = ip
            if self.page == ABOUT_PAGE:
                self.show_ip()

    def on_about(self, value: int) -> bool:
        if value != 0:
            return False
        self.send("page set")
        return True
