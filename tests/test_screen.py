from harness import Harness
from neptune3_screen.screen import display_name, service_version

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
    assert h.sent == []
    assert h.gcodes == []
    assert "unsupported" not in caplog.text


# Рукопожатие n3s-4


def test_own_firmware_answered():
    h = Harness()
    h.run_boot(3)
    assert h.sent.count("page boot") == 1
    assert "page main" in h.sent
    assert h.screen.booted


def test_old_firmware_blocks(caplog):
    h = Harness()
    h.run_boot(2)  # n3s-3: без новых страниц и полей сервис 0.4 не работает
    assert "screen firmware n3s-4 required (interface 2)" in caplog.text
    assert h.sent[-1] == 'boot.t0.txt="Screen firmware n3s-4 required"'
    assert "page main" not in h.sent
    h.press((0x100A, 1))
    assert h.gcodes == []
    h.press((0x4202, 3))  # экран перепрошили: загрузка доходит до главной
    assert "page main" in h.sent
    assert h.screen.booted


def test_screen_did_not_answer_page_boot(caplog):
    h = Harness()
    h.run_boot(None)
    assert h.sent.index("page boot", 1) == h.sent.index("boot.j0.val=50") - 1
    assert h.sent[-1] == 'boot.t0.txt="Screen firmware n3s-4 required"'
    assert "screen firmware n3s-4 required (interface 0)" in caplog.text


def test_shown_page_reported_by_screen():
    h = booted()
    h.press((0x4203, 13))  # страница без полей от сервиса
    assert h.screen.page == 13
    assert h.sent == []


def test_display_name():
    assert display_name("dir/cube.gcode") == "cube"
    assert display_name("part.") == "part"
    assert display_name(".gcode") == ".gcode"
    assert display_name('say "hi".gcode') == "say 'hi'"


def test_service_version_from_pyproject():
    assert service_version() != "dev"
