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
    h.run_boot()
    h.sent.clear()
    return h


def test_refresh_idle():
    h = booted()
    h.screen.refresh()
    assert h.sent == ["printing=0"]


def test_filament_sensor_state_in_refresh():
    h = booted({"filament_switch_sensor filament_sensor": {"enabled": True}})
    h.screen.refresh()
    assert h.sent[0] == "set.va1.val=1"


def test_boot_during_print_shows_print_page():
    h = Harness()
    h.screen.update_status(PRINTING)
    h.run_boot()
    assert h.sent.index("page printpause") > h.sent.index("page main")


# Ответы на опросы экрана


def test_pretemp_poll():
    h = booted({"extruder": {"temperature": 30.0, "target": 200.0}})
    h.press((0x1044, 11))
    assert h.sent == [
        'pretemp.nozzletemp.txt="30 / 200"',
        'pretemp.bedtemp.txt="0 / 0"',
    ]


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
    h.screen.gcode("BED_MESH_CALIBRATE")
    h.finish("Probe triggered prior to movement")
    assert h.sent == ["page err_probefail"]


# Рукопожатие n3s-3


def test_own_firmware_answered():
    h = Harness()
    h.run_boot(2)
    assert h.sent.count("page boot") == 1
    assert "page main" in h.sent and h.screen.booted


def test_old_firmware_blocks(caplog):
    h = Harness()
    h.run_boot(1)
    assert "screen firmware n3s-3 required" in caplog.text
    assert h.sent[-1] == 'boot.t0.txt="Screen firmware n3s-3 required"'
    assert "page main" not in h.sent
    h.press((0x100A, 1))
    assert h.gcodes == []
    h.press((0x4202, 2))  # экран перепрошили: загрузка доходит до главной
    assert "page main" in h.sent and h.screen.booted


def test_screen_did_not_answer_page_boot(caplog):
    h = Harness()
    h.run_boot(None)
    assert h.sent.index("page boot", 1) == h.sent.index("boot.j0.val=50") - 1
    assert h.sent[-1] == 'boot.t0.txt="Screen firmware n3s-3 required"'
    assert "screen firmware n3s-3 required (interface 0)" in caplog.text


def test_shown_page_reported_by_screen():
    h = booted()
    h.press((0x4203, 13))  # страница без полей от сервиса
    assert h.screen.page == 13 and h.sent == []


def test_service_version_from_pyproject():
    from neptune3_screen.screen import service_version

    assert service_version() != "dev"
