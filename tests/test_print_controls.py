"""Кнопки страницы печати, tune, objects и dialog (сценарии screen-controls)."""

from harness import Harness
from neptune3_screen.protocol import Console
from test_printing import printing

PRINT = 0x5002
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


def test_stop_declined():
    h = stop_dialog()
    h.press((DIALOG, 2))
    assert h.sent == ["page 19"]
    assert h.gcodes == []


def test_tile_opens_tune_on_nozzle():
    h = printing()
    h.press((PRINT, 5))
    assert h.screen.tune_select == "nozzle"
    assert h.sent[-1] == "page tune"


def test_pause_at_layer():
    h = printing(print_stats={"state": "printing", "info": {"current_layer": 100}})
    h.screen.update_layer()
    h.press((PRINT, 10))
    assert h.sent[-2:] == ["kbd_num.mode.val=1", "page kbd_num"]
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
