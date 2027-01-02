from harness import Harness
from neptune3_screen.config import MACRO_ICONS, Config
from neptune3_screen.core import AMBER, BLUE, GREEN, TILE

MACROS = [
    "gcode_macro PRINT_START",
    "gcode_macro _HELPER",
    "gcode_macro LOAD_FILAMENT",
    "gcode_macro UNLOAD_FILAMENT",
    "gcode_macro PARK",
    "gcode_macro CLEAN_NOZZLE",
]


def main_shown(h: Harness) -> Harness:
    h.screen.set_macros(MACROS)
    h.sent.clear()
    h.press((0x4203, 1))
    return h


def test_heating():
    h = main_shown(
        Harness().boot(
            extruder={"temperature": 150.0, "target": 215.0},
            heater_bed={"temperature": 60.0, "target": 60.0},
        )
    )
    assert 'main.tnoz.txt="150°"' in h.sent
    assert 'main.tnozt.txt="» 215"' in h.sent
    assert f"main.bnoz.borderc={AMBER}" in h.sent
    assert f"main.bbed.borderc={TILE}" in h.sent
    assert 'main.tstatus.txt="Heating"' in h.sent
    assert f"main.tstatus.bco={AMBER}" in h.sent


def test_ready():
    h = main_shown(Harness().boot(heater_bed={"temperature": 24.0, "target": 0.0}))
    assert 'main.tstatus.txt="Ready"' in h.sent
    assert f"main.tstatus.bco={GREEN}" in h.sent


def test_main_not_shown():
    h = main_shown(Harness().boot())
    h.press((0x4203, 66))  # prepare
    h.sent.clear()
    h.screen.refresh()
    assert not any(c.startswith("main.") for c in h.sent)


def test_main_refreshed_while_shown():
    h = main_shown(Harness().boot())
    h.sent.clear()
    h.screen.refresh()
    assert any(c.startswith("main.tstatus.txt=") for c in h.sent)


def test_print_from_main():
    h = Harness().boot(
        "printing",
        print_stats={"state": "printing", "print_duration": 4320.0},
        virtual_sdcard={"progress": 0.5},
    )
    main_shown(h)
    assert 'main.tstatus.txt="Printing 50% · 1:12"' in h.sent
    assert f"main.tstatus.bco={BLUE}" in h.sent
    h.sent.clear()
    h.press((0x5001, 1))
    assert h.sent[-1] == "page printpause"


def test_status_touch_idle_does_nothing():
    h = main_shown(Harness().boot())
    h.sent.clear()
    h.press((0x5001, 1))
    assert h.sent == []
    assert h.gcodes == []


def test_light():
    h = main_shown(
        Harness().boot(**{"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 0.0]]}})
    )
    assert "main.plight.pic=287" in h.sent  # серая
    h.press((0x5001, 11))
    assert h.gcodes == ["SET_LED LED=LED_Light RED=1 GREEN=1 BLUE=1 WHITE=1 SYNC=0"]
    assert h.sent[-1] == "main.plight.pic=286"  # жёлтая


def test_light_changed_outside_screen():
    h = main_shown(
        Harness().boot(**{"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 0.0]]}})
    )
    h.screen.update_status({"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 1.0]]}})
    h.sent.clear()
    h.screen.refresh()
    assert "main.plight.pic=286" in h.sent


def test_motors_off():
    h = main_shown(Harness().boot())
    h.press((0x5001, 10))
    assert h.gcodes == ["M84"]


def test_motors_off_while_printing():
    h = main_shown(Harness().boot("printing"))
    h.press((0x5001, 10))
    assert h.gcodes == []


def test_home():
    h = main_shown(Harness().boot())
    h.press((0x5001, 9))
    assert h.gcodes == ["G28"]
    assert h.sent[-1] == "page autohome"
    h.finish()
    assert h.sent[-1] == "page main"


def test_stop_while_homing():
    h = main_shown(Harness().boot())
    stopped: list[str] = []
    h.screen.webhook = stopped.append
    h.press((0x5001, 9), (0x4203, 13), (0x5006, 2), (0x4203, 12), (0x5004, 2))
    assert h.sent[-1] == "page 13"  # передумал: снова homing
    h.press((0x4203, 13), (0x5006, 2), (0x4203, 12), (0x5004, 1))
    assert stopped == ["emergency_stop"]


def test_homing_ends_while_confirming_stop():
    h = main_shown(Harness().boot())
    h.press((0x5001, 9), (0x4203, 13), (0x5006, 2), (0x4203, 12))
    h.finish()  # G28 закончился, пока открыт вопрос; Cancel уже в пути
    h.press((0x5004, 2))
    assert h.sent[-1] == "page main"


def test_home_while_printing():
    h = main_shown(Harness().boot("printing"))
    h.press((0x5001, 9), (0x4203, 12))
    assert h.gcodes == []
    assert 'dialog.ttitle.txt="Not available while printing"' in h.sent


def test_sections():
    h = main_shown(Harness().boot())
    h.sent.clear()
    h.press((0x5001, 4), (0x5001, 5), (0x5001, 6), (0x5001, 7), (0x5001, 14))
    assert h.sent == [
        "page files",
        "page prepare",
        "page macro",
        "page set",
        "page calib",
    ]


def test_macro_from_config():
    config = Config(favorite_macros=["LOAD_FILAMENT", "MISSING", "PARK"])
    h = main_shown(Harness(config=config).boot())
    assert 'main.fav0.txt="LOAD F.."' in h.sent  # в одну строку, без переноса
    assert 'main.fav1.txt="PARK"' in h.sent
    assert 'main.fav2.txt=""' in h.sent
    assert "vis pfav0,0" in h.sent
    h.press((0x5001, 20))
    assert h.gcodes == ["LOAD_FILAMENT"]
    h.press((0x5001, 22))  # пустая кнопка
    assert h.gcodes == ["LOAD_FILAMENT"]


def test_macro_icons():
    config = Config(
        favorite_macros=["LOAD_FILAMENT", "PARK"],
        macro_icons={"LOAD_FILAMENT": MACRO_ICONS["load"]},
    )
    h = main_shown(Harness(config=config).boot())
    assert 'main.fav0.txt=""' in h.sent  # иконка без подписи
    assert f"main.pfav0.pic={MACRO_ICONS['load']}" in h.sent
    assert "vis pfav0,1" in h.sent
    assert 'main.fav1.txt="PARK"' in h.sent
    assert "vis pfav1,0" in h.sent


def test_default_favorites_skip_helpers():
    h = main_shown(Harness().boot())
    labels = [c for c in h.sent if c.startswith("main.fav")]
    assert labels == [
        'main.fav0.txt="PRINT .."',
        'main.fav1.txt="LOAD F.."',
        'main.fav2.txt="UNLOAD.."',
        'main.fav3.txt="PARK"',
    ]


def test_print_again(tmp_path):
    (tmp_path / "gcodes").mkdir()
    (tmp_path / "gcodes" / "cube.gcode").write_text("G1\n")
    h = main_shown(
        Harness(tmp_path).boot(
            "complete", print_stats={"state": "complete", "filename": "cube.gcode"}
        )
    )
    assert 'main.tlast.txt="cube"' in h.sent
    h.sent.clear()
    h.press((0x5001, 8))
    assert h.sent == [
        'askprint.t0.txt="cube"',
        'askprint.tinfo.txt=""',
        "page askprint",
    ]
    assert h.screen.selected == "cube.gcode"
    h.run_spawned()


def test_last_file_gone_hides_tile(tmp_path):
    (tmp_path / "gcodes").mkdir()
    h = main_shown(
        Harness(tmp_path).boot(
            print_stats={"state": "complete", "filename": "gone.gcode"}
        )
    )
    assert 'main.tlast.txt=""' in h.sent
    h.sent.clear()
    h.press((0x5001, 8))
    assert h.sent == []


def test_macro_writes_status():
    h = main_shown(Harness().boot(display_status={"message": 'Heating "bed"'}))
    assert "main.tstatus.txt=\"Heating 'bed'\"" in h.sent
