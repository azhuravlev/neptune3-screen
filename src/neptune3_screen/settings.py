"""Настройки: страница set, датчик филамента."""

from .core import Core, Handler

KEY_SETTINGS = 0x103E


class Settings(Core):
    def register(self) -> dict[int, Handler]:
        return {KEY_SETTINGS: self.on_settings}

    def show_sensor(self) -> None:
        if self.sensor in self.status:
            self.send(f"set.va1.val={int(self.sensor_enabled())}")

    def on_settings(self, value: int) -> bool:
        if value == 3:
            self.axis_step = 1.0
            self.send("page premove")
            self.send("premove.unit_move.val=2")
        elif value == 8:
            if self.sensor not in self.status:
                return False
            enable = not self.sensor_enabled()
            self.gcode(
                f"SET_FILAMENT_SENSOR SENSOR={self.sensor_name} ENABLE={int(enable)}"
            )
            self.status[self.sensor]["enabled"] = enable
            self.show_sensor()
        elif value == 9:
            self.send("page pretemp")
        elif value == 11:
            self.send("page set")
        else:
            return False
        return True
