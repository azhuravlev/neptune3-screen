"""Screen без сокета: пишет команды экрану, G-коды и запущенные корутины в списки."""

import asyncio
from pathlib import Path

from neptune3_screen.protocol import Touch
from neptune3_screen.screen import Screen

TEMPS = {
    "extruder": {"temperature": 25.0, "target": 0.0, "can_extrude": False},
    "heater_bed": {"temperature": 24.0, "target": 60.0},
}


# configfile.settings принтера пользователя (выдержка)
SETTINGS = {
    "printer": {"max_z_velocity": 15.0, "max_z_accel": 100.0},
    "extruder": {
        "max_temp": 290.0,
        "rotation_distance": 7.866,
        "microsteps": 16,
        "full_steps_per_rotation": 200,
        "max_extrude_only_velocity": 50.0,
        "max_extrude_only_accel": 1000.0,
    },
    "heater_bed": {"max_temp": 110.0},
}


class Harness:
    def __init__(self, tmp_path: Path | None = None, **options) -> None:
        self.sent: list[str] = []
        self.gcodes: list[str] = []
        self.dones: list = []
        self.spawned: list = []
        if tmp_path is not None:
            options.setdefault("gcodes_dir", tmp_path / "gcodes")
            options.setdefault("state_path", tmp_path / "state.json")
        self.screen = Screen(
            self.sent.append,
            self._gcode,
            self.spawned.append,
            boot_step_delay=0,
            preview_delay=0,
            **options,
        )
        self.screen.set_settings(SETTINGS)
        self.time = 0.0  # монотонные часы сервиса, тесты двигают их сами
        self.screen.clock = lambda: self.time

    def _gcode(self, script, done) -> None:
        self.gcodes.append(script)
        self.dones.append(done)

    def run_boot(self, interface: int | None = 3) -> None:
        """Загрузка; экран отвечает на page boot рукопожатием interface.

        interface=None — экран молчит.
        """

        async def run():
            task = asyncio.create_task(self.screen.boot())
            await asyncio.sleep(0)  # page boot отправлен
            if interface is not None:
                self.press((0x4202, interface))
            await task

        asyncio.run(run())
        self.run_spawned()  # превью и метаданные печати, начатые загрузкой

    def boot(self, state="standby", **status) -> "Harness":
        self.screen.update_status({"print_stats": {"state": state}, **TEMPS, **status})
        self.run_boot()
        self.sent.clear()
        return self

    def press(self, *touches) -> None:
        for addr, value in touches:
            self.screen.on_touch(Touch(addr, value))

    def finish(self, error: str | None = None, index: int = -1) -> None:
        """Klipper закончил G-код (index) успешно или с ошибкой."""
        self.dones[index](error)

    def run_spawned(self) -> None:
        async def run_all():
            for coro in self.spawned:
                await coro

        asyncio.run(run_all())
        self.spawned.clear()
