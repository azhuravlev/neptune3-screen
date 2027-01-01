"""Настройки (страница set) и About; звук, яркость и гашение экран хранит сам в EEPROM."""

import socket

from .core import RED, Handler, service_version
from .dialog import Button, Dialog

SET_PAGE, ABOUT_PAGE = 11, 70  # кнопки — общий адрес 0x5008
FIRMWARE = "n3s-3"


def host_address() -> str | None:
    """IPv4 хоста в локальной сети, без Moonraker.

    UDP connect к адресу-литералу ничего не отправляет и не ходит в DNS: ядро
    только выбирает исходящий адрес по маршруту. Без маршрута — None.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip


class Settings(Dialog):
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
        if not self.page_fresh:
            return  # версии и IP за время показа не меняются
        self.send(f'about.tsvc.txt="Service {service_version()}"')
        self.send(f'about.tfw.txt="Screen {FIRMWARE}"')
        self.send(f'about.tklip.txt="Klipper {self.klipper_version or "?"}"')
        ip = host_address()
        self.send(f'about.tip.txt="{ip or "IP unknown"}"')
        self.send(f'about.qr.txt="{f"http://{ip}/" if ip else ""}"')

    def on_about(self, value: int) -> bool:
        if value != 0:
            return False
        self.send("page set")
        return True
