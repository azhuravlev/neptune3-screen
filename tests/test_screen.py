import asyncio

from harness import Harness

PRINTING = {
    "print_stats": {
        "state": "printing",
        "filename": "cube.gcode",
        "print_duration": 3900.0,
    },
    "virtual_sdcard": {"progress": 0.42},
    "gcode_move": {
        "speed_factor": 1.0,
        "gcode_position": [10.0, 20.0, 3.2, 0.0],
        "homing_origin": [0.0, 0.0, 0.0],
    },
    "fan": {"speed": 1.0},
}


def booted(status=None):
    h = Harness()
    h.screen.update_status(status or {})
    asyncio.run(h.screen.boot())
    h.sent.clear()
    return h


def test_main_temps():
    h = booted(
        {
            "extruder": {"temperature": 25.6, "target": 0.0},
            "heater_bed": {"temperature": 60.2, "target": 60.0},
            "fan": {"speed": 0.0},
        }
    )
    h.screen.refresh()
    assert h.sent == [
        "set.va0.val=0",
        "printing=0",
        'main.nozzletemp.txt="25 / 0"',
        'main.bedtemp.txt="60 / 60"',
    ]


def test_print_keeps_screen_awake():
    h = booted()
    h.screen.update_status(PRINTING)
    assert "dim=multiset.h0.val" in h.sent
    h.sent.clear()
    h.screen.refresh()
    assert "printing=1" in h.sent


def test_filament_sensor_state_in_refresh():
    h = booted({"filament_switch_sensor filament_sensor": {"enabled": True}})
    h.screen.refresh()
    assert h.sent[0] == "set.va1.val=1"


def test_print_page_data():
    h = booted()
    h.screen.update_status(PRINTING)
    h.sent.clear()
    h.screen.refresh()
    assert 'printpause.printtime.txt="1 h 5 min"' in h.sent
    assert "printpause.printprocess.val=42" in h.sent
    assert 'printpause.printvalue.txt="42"' in h.sent
    assert 'printpause.printspeed.txt="100"' in h.sent
    assert 'printpause.fanspeed.txt="255"' in h.sent
    assert "printpause.zvalue.val=32" in h.sent


def test_no_print_data_when_idle():
    h = booted()
    h.screen.refresh()
    assert not any(c.startswith("printpause.") for c in h.sent)


def test_screen_requests_print_data():
    h = booted(PRINTING)
    h.sent.clear()
    h.press((0x1044, 10))
    assert "printpause.printprocess.val=42" in h.sent


def test_print_started_from_mainsail():
    h = booted({"print_stats": {"state": "standby"}})
    h.screen.update_status(
        {"print_stats": {"state": "printing", "filename": 'cube "v2".gcode'}}
    )
    assert h.sent == [
        "printpause.t0.txt=\"cube 'v2'\"",
        "restFlag1=0",
        "restFlag2=1",
        "dim=multiset.h0.val",
        "page printpause",
    ]


def test_long_file_name_truncated():
    h = booted({"print_stats": {"state": "standby"}})
    h.screen.update_status({"print_stats": {"state": "printing", "filename": "a" * 50}})
    assert h.sent[0] == f'printpause.t0.txt="{"a" * 37}.."'


def test_resume_is_not_a_new_print():
    h = booted({"print_stats": {"state": "paused"}})
    h.screen.update_status({"print_stats": {"state": "printing"}})
    assert h.sent == []


def test_print_complete():
    h = booted(PRINTING)
    h.sent.clear()
    h.screen.update_status({"print_stats": {"state": "complete"}})
    assert h.sent == [
        "printpause.printprocess.val=100",
        'printpause.printvalue.txt="100"',
        "page printfinish",
    ]


def test_print_cancelled():
    h = booted(PRINTING)
    h.sent.clear()
    h.screen.update_status({"print_stats": {"state": "cancelled"}})
    assert h.sent == ["page main"]


def test_reopen_print_page():
    h = booted(PRINTING)
    h.sent.clear()
    h.press((0x1044, 22))
    assert h.sent == [
        "main.va0.val=1",
        'printpause.t0.txt="cube"',
        "printpause.printprocess.val=42",
        'printpause.printvalue.txt="42"',
    ]


def test_boot_during_print_shows_print_page():
    h = Harness()
    h.screen.update_status(PRINTING)
    asyncio.run(h.screen.boot())
    assert h.sent[-1] == "page printpause"


# Ответы на опросы экрана


def test_temperature_poll():
    h = booted({"extruder": {"temperature": 30.0, "target": 200.0}})
    h.press((0x1044, 11))
    assert h.sent == ['main.nozzletemp.txt="30 / 200"', 'main.bedtemp.txt="0 / 0"']


def test_page_change_sends_z_offset():
    h = booted({"gcode_move": {"homing_origin": [0.0, 0.0, 0.12]}})
    h.press((0x110E, 1))
    assert h.sent == ["leveldata.z_offset.val=12"]


def test_hardware_test_offer_ignored_silently(caplog):
    h = booted()
    h.press((0x2202, 0x0F))
    assert h.sent == [] and h.gcodes == []
    assert "unsupported" not in caplog.text


# Страницы ошибок


def test_shutdown_heater_page():
    h = booted()
    h.screen.show_shutdown("Heater extruder not heating at expected rate")
    assert h.sent == ["page err_nozzleheat"]


def test_shutdown_unknown_message_keeps_page():
    h = booted()
    h.screen.show_shutdown("Lost communication with MCU 'mcu'")
    assert h.sent == []


def test_homing_error_page():
    h = booted()
    h.press((0x1046, 4))
    h.finish("No trigger on x after full movement")
    assert h.sent == ["page autohome", "page err_homefail"]


def test_probe_error_page():
    h = booted()
    h.press((0x1044, 9))
    h.finish("Probe triggered prior to movement")
    assert h.sent == ["page err_probefail"]


def test_own_firmware_no_boot_retry():
    h = Harness()
    h.screen.boot_step_delay = 0

    async def run():
        task = asyncio.create_task(h.screen.boot())
        await asyncio.sleep(0)  # page boot отправлен, экран отвечает рукопожатием
        h.press((0x4202, 1))
        await task

    asyncio.run(run())
    assert h.sent.count("page boot") == 1 and h.screen.own_firmware


def test_service_version_from_pyproject():
    from neptune3_screen.screen import service_version

    assert service_version() != "dev"
