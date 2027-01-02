"""Журнал, диалоги макросов, страница error и E-stop.

Спеки screen-messages и screen-status, группа 8.
"""

from datetime import datetime

from harness import Harness
from neptune3_screen.core import BLUE, RED
from test_printing import FakeMoonraker

PAGE = 0x4203
DIALOG = 0x5004
SHARED = 0x5008


class Webhooks(list):
    def __call__(self, method: str) -> None:
        self.append(method)


def booted(**options) -> Harness:
    h = Harness(**options).boot()
    h.screen.now = lambda: datetime(2026, 12, 31, 3, 15)
    return h


def test_macro_asks():
    h = booted()
    h.screen.on_gcode_output(
        "// action:prompt_begin Filament\n"
        "// action:prompt_text Is filament loaded?\n"
        "// action:prompt_button Yes|RESUME|primary\n"
        "// action:prompt_button No|CANCEL_PRINT|error\n"
        "// action:prompt_show"
    )
    assert "page dialog" in h.sent
    h.press((PAGE, 12))
    assert 'dialog.ttitle.txt="Filament"' in h.sent
    assert 'dialog.ttext.txt="Is filament loaded?"' in h.sent
    assert 'dialog.b1.txt="Yes"' in h.sent
    assert f"dialog.b1.bco={BLUE}" in h.sent
    assert f"dialog.b2.bco={RED}" in h.sent
    assert "vis b3,0" in h.sent
    h.press((DIALOG, 1))
    assert h.gcodes == ["RESUME"]


def test_more_than_three_buttons():
    h = booted()
    lines = ["// action:prompt_begin Pick"]
    lines += [f"// action:prompt_button B{i}|G{i}" for i in range(5)]
    lines += ["// action:prompt_show"]
    h.screen.on_gcode_output("\n".join(lines))
    h.press((PAGE, 12))
    assert 'dialog.b3.txt="B2"' in h.sent
    assert not any("B3" in c for c in h.sent if c.startswith("dialog."))
    assert "5 buttons" in h.screen.journal[0][1]


def test_prompt_end_closes_dialog():
    h = booted()
    h.press((PAGE, 1))
    h.screen.on_gcode_output("// action:prompt_begin Wait\n// action:prompt_show")
    h.press((PAGE, 12))
    h.sent.clear()
    h.screen.on_gcode_output("// action:prompt_end")
    assert h.sent[0] == "page 1"


def test_error_at_night():
    h = booted()
    h.screen.on_gcode_output("!! Move out of range: 300.000 0.000 0.000 [0.000]")
    h.press((PAGE, 1))
    assert "main.pjrnl.pic=249" in h.sent
    assert f"main.tstatus.bco={RED}" in h.sent
    h.press((PAGE, 67))
    assert (
        'journal.e1.txt="03:15 Move out of range:\\r300.000 0.000 0.000 [0.000]"'
        in h.sent
    )
    h.sent.clear()
    h.press((PAGE, 1))
    assert "main.pjrnl.pic=267" in h.sent  # журнал открыт — отметка снята


def test_m117_goes_to_journal():
    h = booted()
    h.screen.update_status({"display_status": {"message": "Heating bed"}})
    assert h.screen.journal[0] == ("03:15", "Heating bed")


def test_deprecated_option():
    h = booted()
    warning = {
        "type": "deprecated_option",
        "message": "Option 'x' in section 'y' is deprecated",
    }
    h.screen.update_status({"configfile": {"warnings": [warning]}})
    h.press((PAGE, 67), (PAGE, 1))
    assert "main.pjrnl.pic=249" in h.sent  # предупреждение есть — значок остаётся
    assert any("is deprecated" in text for _, text in h.screen.journal)


def test_moonraker_warning():
    moonraker = FakeMoonraker()

    async def server_info():
        return {"warnings": ["Unparsed config option"]}

    moonraker.server_info = server_info
    h = Harness(moonraker=moonraker).boot()
    assert any("Unparsed config option" in text for _, text in h.screen.journal)


def test_thermistor():
    webhooks = Webhooks()
    h = booted(webhook=webhooks)
    h.screen.update_status({"webhooks": {"state": "shutdown"}})
    h.screen.show_shutdown("ADC out of range")
    assert h.sent[-1] == "page error"
    h.press((PAGE, 69))
    assert 'error.tmsg.txt="ADC out of range"' in h.sent
    assert 'error.thint.txt="check thermistor wiring"' in h.sent
    assert "vis b1,1" in h.sent
    assert "vis b4,0" in h.sent
    h.press((SHARED, 2))
    assert webhooks == ["gcode/firmware_restart"]


def test_nozzle_not_heating():
    h = booted()
    h.screen.show_shutdown("Heater extruder not heating at expected rate")
    h.press((PAGE, 69))
    assert 'error.thint.txt="check heater and thermistor"' in h.sent
    assert "vis b2,1" in h.sent


def test_no_reboot_without_moonraker():
    h = booted()
    h.screen.show_shutdown("Lost communication with MCU 'mcu'")
    h.press((PAGE, 69))
    assert "vis b1,1" in h.sent
    assert "vis b2,1" in h.sent
    assert "vis b3,0" in h.sent


def test_reboot_host():
    moonraker = FakeMoonraker()
    h = Harness(moonraker=moonraker).boot()
    h.screen.show_shutdown("Lost communication with MCU 'mcu'")
    h.press((PAGE, 69))
    assert "vis b3,1" in h.sent
    h.press((PAGE, 69), (SHARED, 3), (PAGE, 12), (DIALOG, 1))
    h.run_spawned()
    assert moonraker.calls == ["reboot"]


def test_endstop_not_triggered():
    h = booted()
    h.press((0x1046, 4))
    h.finish("No trigger on x after full movement")
    assert h.sent == ["page autohome", "page error"]
    h.press((PAGE, 69))
    assert 'error.tmsg.txt="No trigger on x after full\\rmovement"' in h.sent
    assert 'error.thint.txt="check X endstop"' in h.sent
    assert "vis b1,0" in h.sent
    assert "vis b4,1" in h.sent
    h.press((SHARED, 4))
    assert h.sent[-1] == "page main"


def test_error_before_page_reported():
    h = booted()
    h.press((0x1046, 4))  # autohome ещё не сообщила о показе
    h.finish("Must home axis first")
    assert h.sent == ["page autohome", "page error"]


def test_error_outside_waiting():
    h = booted()
    h.screen.gcode("FOO")
    h.finish('Unknown command:"FOO"')
    assert h.sent == []


def test_long_journal_entry():
    h = booted()
    h.screen.on_gcode_output("!! " + "Something went wrong again " * 8)
    h.press((PAGE, 67))
    entry = next(c for c in h.sent if c.startswith("journal.e1.txt="))
    assert entry.count("\\r") == 2
    assert entry.endswith('.."')


def test_probe_error():
    h = booted()
    h.screen.gcode("BED_MESH_CALIBRATE")
    h.finish("Probe triggered prior to movement")
    assert h.sent == ["page error"]


def test_emergency_stop():
    webhooks = Webhooks()
    h = booted(webhook=webhooks)
    h.press((PAGE, 1), (0x5001, 12))
    assert webhooks == []  # без подтверждения не отправляется
    h.press((PAGE, 12), (DIALOG, 1))
    assert webhooks == ["emergency_stop"]
    # error открывает только ответ Klipper: не прошла команда — экран не заперт
    assert "page error" not in h.sent
    h.screen.update_status({"webhooks": {"state": "shutdown"}})
    h.screen.show_shutdown("Shutdown due to webhooks request")
    h.press((PAGE, 69))
    assert 'error.thint.txt="E-stop: press Firmware restart"' in h.sent


def test_emergency_stop_from_print_page():
    webhooks = Webhooks()
    h = booted(webhook=webhooks)
    h.press((PAGE, 19), (0x5002, 8), (PAGE, 12), (DIALOG, 2))
    assert webhooks == []
    assert h.sent[-1] == "page 19"
