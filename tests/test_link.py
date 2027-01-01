import asyncio

from fake_klippy import FakeKlippy
from neptune3_screen.__main__ import run


def run_service(tmp_path, scenario, state="ready", interface=2):
    async def main():
        fake = FakeKlippy(str(tmp_path / "k.sock"))
        fake.state = state
        fake.interface = interface
        await fake.start()
        service = asyncio.create_task(
            run(fake.path, "screen", retry_delay=0.01, boot_step_delay=0)
        )
        try:
            await scenario(fake)
        finally:
            service.cancel()
            fake.close()
        assert fake.unknown == []  # сервис звал методы, которых у Klipper нет

    asyncio.run(main())


def test_failed_webhook_goes_to_journal(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.method_errors.add("emergency_stop")
        # главная (1) → E-stop (0x5001 = 12) → диалог (12) → подтверждение
        for frame in ("42030100 01", "50010100 0c", "42030100 0c", "50040100 01"):
            fake.touch(bytes.fromhex("5aa50683" + frame.replace(" ", "")))
        await fake.wait_for(lambda: fake.webhooks == ["emergency_stop"])
        await asyncio.sleep(0.05)  # ответ с ошибкой дошёл до сервиса
        fake.touch(bytes.fromhex("5aa50683420301 0043".replace(" ", "")))  # journal
        await fake.wait_for(
            lambda: any("emergency_stop failed" in c for c in fake.commands)
        )
        assert "page error" not in fake.commands

    run_service(tmp_path, scenario)


def test_boot_after_ready(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        assert fake.commands[0] == "page boot"
        progress = [f"boot.j0.val={i}" for i in range(101)]
        assert fake.commands[1:102] == progress
        assert fake.commands[102] == "page main"

    run_service(tmp_path, scenario)


def test_stock_screen_stays_on_boot(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "boot.j0.val=100" in fake.commands)
        await fake.wait_for(lambda: fake.commands[-1].startswith("boot.t0.txt="))
        # без рукопожатия 0x4202 на середине page boot повторяется
        assert fake.commands.count("page boot") == 2
        assert fake.commands[-1] == 'boot.t0.txt="Screen firmware n3s-3 required"'
        assert "page main" not in fake.commands

    run_service(tmp_path, scenario, interface=None)


def test_subscriptions(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        subscribed = fake.subscribed
        assert "info" in subscribed["print_stats"]
        assert subscribed["display_status"] == ["message"]
        assert "excluded_objects" in subscribed["exclude_object"]
        assert {"profile_name", "profiles", "probed_matrix", "mesh_min"} <= set(
            subscribed["bed_mesh"]
        )
        assert subscribed["screws_tilt_adjust"] == ["error", "results"]
        assert "is_active" in subscribed["manual_probe"]
        assert subscribed["configfile"] == ["warnings"]

    run_service(tmp_path, scenario)


def test_no_boot_until_ready(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: fake.connections == 1)
        await asyncio.sleep(0.1)
        assert fake.commands == []
        fake.state = "ready"
        await fake.wait_for(lambda: "page main" in fake.commands)

    run_service(tmp_path, scenario, state="startup")


def test_klipper_restart_reboots_screen(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.drop_clients()
        await fake.wait_for(lambda: fake.commands.count("page main") == 2)
        assert fake.connections == 2
        assert fake.commands.count("page boot") == 2

    run_service(tmp_path, scenario)


def test_shutdown_error_page_and_firmware_restart(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.state = "shutdown"
        message = "Heater extruder not heating at expected rate"
        state = {"state": "shutdown", "state_message": message}
        fake.notify({"method": "status", "params": {"status": {"webhooks": state}}})
        await fake.wait_for(lambda: "page error" in fake.commands)
        # сеанс жив: экран сообщил о показе error, нажата Firmware restart
        fake.touch(bytes.fromhex("5aa5068342030100 45".replace(" ", "")))
        await fake.wait_for(
            lambda: 'error.thint.txt="check heater and thermistor"' in fake.commands
        )
        fake.touch(bytes.fromhex("5aa50683500801 0002".replace(" ", "")))
        await fake.wait_for(lambda: fake.webhooks == ["gcode/firmware_restart"])
        # Klipper перезапустился и закрыл соединение: экран загружается заново
        fake.state = "ready"
        fake.drop_clients()
        await fake.wait_for(lambda: fake.commands.count("page main") == 2)

    run_service(tmp_path, scenario)


def test_klipper_in_shutdown_at_start_shows_error(tmp_path):
    async def scenario(fake):
        fake.status = {
            "webhooks": {"state": "shutdown", "state_message": "ADC out of range"}
        }
        await fake.wait_for(lambda: "page error" in fake.commands)

    run_service(tmp_path, scenario, state="shutdown")


def console_frame(text: str) -> bytes:
    data = bytes([0x42, 0x42, 0x01, len(text)]) + text.encode()
    return bytes([0x5A, 0xA5, len(data)]) + data


def console_lines(fake) -> list[str]:
    prefix = 'console.buf.txt="'
    return [c[len(prefix) : -3] for c in fake.commands if c.startswith(prefix)]


def test_console_command(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.touch(console_frame("G28"))
        await fake.wait_for(lambda: fake.gcodes == ["G28"])
        fake.gcode_output("// homing done")
        fake.gcode_output("B:60.0 /60.0 T0:25.0 /0.0")  # температура в консоль не идёт
        fake.gcode_output('echo: "ok"')
        await fake.wait_for(lambda: len(console_lines(fake)) == 3)
        assert console_lines(fake) == ["> G28", "< homing done", "< 'ok'"]
        assert fake.commands[-2:] == [
            "console.buf.txt+=console.slt0.txt",
            "console.slt0.txt=console.buf.txt",
        ]

    run_service(tmp_path, scenario)


def test_console_error(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.gcode_errors.add("FOO")
        fake.touch(console_frame("FOO"))
        await fake.wait_for(lambda: len(console_lines(fake)) == 2)
        assert console_lines(fake) == ["> FOO", "< !! rejected"]
        fake.touch(console_frame("M84"))  # сервис жив
        await fake.wait_for(lambda: fake.gcodes[-1:] == ["M84"])

    run_service(tmp_path, scenario)


def test_macro_list(tmp_path):
    async def scenario(fake):
        fake.objects = [
            "gcode_macro PRINT_START",
            "extruder",
            "gcode_macro LOAD_FILAMENT",
            "gcode_macro _HELPER",
        ]
        await fake.wait_for(
            lambda: 'macro.cb0.path+="\r\nLOAD_FILAMENT"' in fake.commands
        )
        start = fake.commands.index('macro.cb0.path=""')
        assert fake.commands[start : start + 3] == [
            'macro.cb0.path=""',
            'macro.cb0.path+="PRINT_START"',
            'macro.cb0.path+="\r\nLOAD_FILAMENT"',
        ]

    run_service(tmp_path, scenario)


def test_screen_restart_touch(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.touch(bytes.fromhex("5aa506831044 01000c"))
        await fake.wait_for(lambda: "tm1.en=1" in fake.commands[-1:])
        assert fake.commands[-3:] == ["tm0.en=0", "va0.val=0", "tm1.en=1"]

    run_service(tmp_path, scenario)
