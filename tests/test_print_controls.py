"""Кнопки страницы печати, tune, objects и dialog (сценарии screen-controls)."""

from harness import Harness
from neptune3_screen.protocol import Console
from test_printing import printing

PRINT = 0x5002
TUNE = 0x5005
OBJECTS = 0x5008
DIALOG = 0x5004
PAGE = 0x4203


def test_pause():
    h = printing()
    h.press((PRINT, 2))
    assert h.gcodes == ["PAUSE"]
    h.screen.update_status({"print_stats": {"state": "paused"}})
    h.sent.clear()
    h.screen.show_print_page()
    assert 'printpause.tpause.txt="Resume"' in h.sent


def test_pause_without_print():
    h = Harness().boot()
    h.press((PRINT, 2))
    assert h.gcodes == []


def test_resume():
    h = printing()
    h.screen.update_status({"print_stats": {"state": "paused"}})
    h.press((PRINT, 2))
    assert h.gcodes == ["RESUME"]


def stop_dialog() -> Harness:
    h = printing()
    h.press((PRINT, 4))
    assert "page dialog" in h.sent
    h.sent.clear()
    h.press((PAGE, 12))
    assert 'dialog.ttitle.txt="Stop print?"' in h.sent
    assert 'dialog.b1.txt="Stop"' in h.sent
    assert "vis b3,0" in h.sent
    h.sent.clear()
    return h


def test_stop_confirmed():
    h = stop_dialog()
    h.press((DIALOG, 1))
    assert h.gcodes == ["CANCEL_PRINT"]
    h.screen.update_status({"print_stats": {"state": "cancelled"}})
    assert h.sent[-1] == "page main"
    h.run_spawned()  # история для Print again


def test_stop_declined():
    h = stop_dialog()
    h.press((DIALOG, 2))
    assert h.sent == ["page 19"]
    assert h.gcodes == []


def tune(select: int, step: int) -> Harness:
    h = printing(
        heater_bed={"target": 60.0, "temperature": 60.0},
        gcode_move={"homing_origin": [0.0, 0.0, 0.0]},
    )
    h.press((PRINT, 3), (PAGE, 31), (TUNE, select), (TUNE, step))
    return h


def test_tune_bed_plus_5():
    h = tune(2, 8)
    h.press((TUNE, 10))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=65"]
    assert 'tune.tvalue.txt="65"' in h.sent


def test_tune_z_down():
    h = tune(6, 7)
    h.press((TUNE, 11))
    assert h.gcodes == ["SET_GCODE_OFFSET Z_ADJUST=-0.01 MOVE=1"]
    assert 'tune.tvalue.txt="-0.01"' in h.sent
    assert "vis bapply,1" in h.sent


def test_tune_limits():
    h = tune(4, 9)  # скорость, шаг 10
    h.screen.status["gcode_move"]["speed_factor"] = 2.95
    h.press((TUNE, 10))
    h.screen.status["gcode_move"]["speed_factor"] = 0.15
    h.press((TUNE, 11))
    h.press((TUNE, 3), (TUNE, 10))  # обдув 0 % + 10
    assert h.gcodes == ["M220 S300", "M220 S10", "M106 S26"]


def test_tune_apply_probe():
    h = tune(6, 7)
    h.press((TUNE, 12))
    assert h.gcodes == ["Z_OFFSET_APPLY_PROBE"]
    h.finish()
    assert "page dialog" in h.sent


def test_tile_opens_tune_on_nozzle():
    h = printing()
    h.press((PRINT, 5))
    assert h.screen.tune_select == "nozzle"
    assert h.sent[-1] == "page tune"


def test_exclude_object():
    h = printing(
        exclude_object={
            "objects": [{"name": "part_1"}, {"name": "part_2"}],
            "excluded_objects": [],
            "current_object": "part_1",
        }
    )
    h.press((PRINT, 9), (PAGE, 68))
    assert 'objects.b1.txt=" » part_1"' in h.sent
    assert 'objects.b2.txt="   part_2"' in h.sent
    assert 'objects.tpage.txt="1/1"' in h.sent
    h.press((OBJECTS, 2), (PAGE, 12), (DIALOG, 1))
    assert h.gcodes == ["EXCLUDE_OBJECT NAME=part_2"]
    h.sent.clear()
    h.press((PAGE, 68))
    assert 'objects.b2.txt=" × part_2"' in h.sent


def test_objects_hint():
    h = printing()
    h.press((PRINT, 9), (PAGE, 68))
    assert any("Label objects" in c for c in h.sent)


def test_pause_at_layer():
    info = {"current_layer": 100, "total_layer": 218}
    h = printing(print_stats={"state": "printing", "info": info})
    h.screen.update_layer()
    h.press((PRINT, 10))
    assert h.sent[-3:] == [
        'kbd_num.ttitle.txt="Pause at layer (now 100 of 218)"',
        "kbd_num.mode.val=1",
        "page kbd_num",
    ]
    h.screen.on_number("50")  # не больше текущего — не принимается
    assert h.screen.pause_layer == 0
    h.screen.on_console(Console(0x4204, "120"))  # кадр kbd_num в режиме 1
    h.sent.clear()
    h.screen.show_print_page()
    assert 'printpause.tpal.txt="L120"' in h.sent
    for layer in (119, 120, 121):
        h.screen.update_status({"print_stats": {"info": {"current_layer": layer}}})
        h.screen.update_layer()
    assert h.gcodes == ["PAUSE"]
    assert h.screen.pause_layer == 0


def test_pause_at_layer_cleared():
    h = printing()
    h.screen.on_number("120")
    h.press((PRINT, 10))
    assert h.screen.pause_layer == 0
    h.screen.on_number("120")
    h.screen.update_status({"print_stats": {"state": "complete"}})
    assert h.screen.pause_layer == 0
