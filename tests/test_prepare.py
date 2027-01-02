"""Раздел prepare, филамент и позиции (сценарии screen-controls, группа 6)."""

from harness import Harness
from neptune3_screen.config import Config
from neptune3_screen.core import BLUE

SHARED = 0x5007
PAGE = 0x4203
HOMED = {"toolhead": {"homed_axes": "xyz"}}
MACROS = ["gcode_macro LOAD_FILAMENT", "gcode_macro UNLOAD_FILAMENT"]


def on_page(
    page: int, *, state="standby", macros=MACROS, config=None, **status
) -> Harness:
    h = Harness(config=config).boot(state, **status)
    h.screen.set_macros(macros)
    h.press((PAGE, page))
    h.sent.clear()
    return h


def test_prepare_tiles():
    h = on_page(66)
    h.press((SHARED, 3), (SHARED, 1))
    assert h.sent == ["page filament", "page premove", "premove.unit_move.val=2"]
    h.press((SHARED, 5))
    assert h.gcodes == ["G28"]
    assert h.sent[-1] == "page autohome"
    h.finish()
    assert h.sent[-1] == "page prepare"


def test_load_petg():
    h = on_page(71)
    h.press((SHARED, 13), (SHARED, 1))
    assert h.gcodes == ["LOAD_FILAMENT TEMP=220"]
    assert f"filament.bp3.bco={BLUE}" in h.sent


def test_load_without_macro():
    h = on_page(71, macros=[])
    h.press((SHARED, 1))
    assert h.gcodes == []
    assert any("No LOAD_FILAMENT macro" in c for c in h.sent)


def test_unload_only_on_pause():
    h = on_page(71, state="printing")
    h.press((SHARED, 2))
    assert h.gcodes == []
    h.screen.update_status({"print_stats": {"state": "paused"}})
    h.press((SHARED, 2))
    assert h.gcodes == ["UNLOAD_FILAMENT TEMP=200"]


def test_cold_nozzle():
    h = on_page(71, extruder={"temperature": 30.0, "target": 0.0})
    h.press((SHARED, 21), (SHARED, 3))
    assert h.gcodes == []
    assert "page dialog" in h.sent
    h.press((PAGE, 12), (0x5004, 1))  # Heat to 200°
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=200"]
    assert h.sent[-1] == "page 71"


def test_extrude_hot():
    h = on_page(71, extruder={"temperature": 215.0, "target": 215.0})
    h.press((SHARED, 22), (SHARED, 4), (SHARED, 5))
    assert h.gcodes == ["M83\nG1 E-50 F300", "M83\nG1 E50 F300"]


def test_park_for_nozzle_cleaning():
    config = Config(positions={"park": {"x": 117.0, "y": 220.0, "z": 60.0}})
    h = on_page(72, config=config, **HOMED)
    h.screen.show_positions()
    assert 'positions.b1.txt=" park\\r X117 Y220 Z60"' in h.sent
    h.press((SHARED, 1))
    assert h.gcodes == ["G90\nG1 X117 Y220 Z60 F6000"]


def test_position_homes_first_and_not_while_printing():
    config = Config(positions={"park": {"x": 117.0, "y": 220.0}})
    h = on_page(72, config=config)
    h.press((SHARED, 1))
    assert h.gcodes == ["G28\nG90\nG1 X117 Y220 F6000"]
    h = on_page(72, state="printing", config=config, **HOMED)
    h.press((SHARED, 1))
    assert h.gcodes == []
