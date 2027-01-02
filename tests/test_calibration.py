"""Калибровка: карта, Z-offset, винты, PID (сценарии screen-calibration, группа 7)."""

from harness import SETTINGS, Harness
from neptune3_screen.core import AMBER, BLUE, GREEN, RED

SHARED = 0x5006
PAGE = 0x4203
DIALOG = 0x5004
HOMED = {"toolhead": {"homed_axes": "xyz"}}
MESH_6 = [[-0.04 + 0.005 * (r * 6 + c) for c in range(6)] for r in range(6)]
MESH_6[5][5] = 0.24


def on_page(page: int, *, state="standby", settings=None, **status) -> Harness:
    h = Harness().boot(state, **HOMED, **status)
    if settings is not None:
        h.screen.set_settings(settings)
    h.press((PAGE, page))
    return h


def confirm(h: Harness, button: int) -> None:
    """Диалог открыт: экран сообщил о показе, нажата кнопка."""
    h.press((PAGE, 12), (DIALOG, button))


def fills(h: Harness) -> list[str]:
    return [c for c in h.sent if c.startswith("fill ")]


def test_mesh_6x6():
    mesh = {"profile_name": "default", "probed_matrix": MESH_6}
    h = on_page(61, bed_mesh=mesh)
    assert len(fills(h)) == 36
    stats = next(c for c in h.sent if c.startswith("mesh.tstats"))
    assert "min -0.04" in stats
    assert "max 0.24" in stats
    assert "range 0.28" in stats
    assert 'mesh.tprof.txt="default"' in h.sent


def test_other_grid_size():
    matrix = [[0.01 * c for c in range(9)] for _ in range(9)]
    h = on_page(61, bed_mesh={"probed_matrix": matrix})
    assert len(fills(h)) == 81


def test_no_mesh():
    h = on_page(61, bed_mesh={"probed_matrix": [[]], "mesh_matrix": [[]]})
    assert 'mesh.tstats.txt="No mesh"' in h.sent
    assert not fills(h)


def test_load_hot_profile():
    profiles = {"default": {}, "default-hot": {}}
    mesh = {"profile_name": "default", "profiles": profiles, "probed_matrix": MESH_6}
    h = on_page(61, bed_mesh=mesh)
    h.press((SHARED, 1))
    h.press((PAGE, 12))
    assert 'dialog.b2.txt="default-hot"' in h.sent
    h.press((DIALOG, 2))  # default-hot
    confirm(h, 1)  # Load
    assert h.gcodes == ["BED_MESH_PROFILE LOAD=default-hot"]
    assert h.sent[-1] == "page 61"  # остаёмся на mesh, а не уходим на главную
    hot = [[v + 0.1 for v in row] for row in MESH_6]
    h.sent.clear()
    h.press((PAGE, 61))
    assert 'mesh.tprof.txt="default-hot loaded"' in h.sent
    assert f"mesh.tprof.pco={GREEN}" in h.sent
    h.screen.update_status(
        {"bed_mesh": {"profile_name": "default-hot", "probed_matrix": hot}}
    )
    h.sent.clear()
    h.screen.show_page()  # refresh: карта сменилась, перерисовать
    assert len(fills(h)) == 36
    assert 'mesh.tprof.txt="default-hot loaded"' in h.sent  # пока mesh открыта
    h.press((SHARED, 0), (PAGE, 61))  # ушли в calib и вернулись
    assert 'mesh.tprof.txt="default-hot"' in h.sent


def heat_for_mesh() -> Harness:
    """Calibrate → Heat 140°/60°, экран показал wait; температуры ещё низкие."""
    h = on_page(61, bed_mesh={"profile_name": "default", "probed_matrix": MESH_6})
    h.press((SHARED, 2))
    confirm(h, 1)  # Heat 140°/60°
    assert h.gcodes == [
        "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=140",
        "SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=60",
    ]  # без M190/M109: их не отменить
    assert h.sent[-1] == "page wait"
    h.sent.clear()
    h.press((PAGE, 27))
    assert 'wait.ttemp.txt="25/140° · 24/60°"' in h.sent
    assert "vis bcancel,1" in h.sent
    return h


def test_calibrate_and_save():
    h = heat_for_mesh()
    h.screen.update_status(
        {"extruder": {"temperature": 139.0}, "heater_bed": {"temperature": 60.4}}
    )
    h.screen.show_page()  # плановое обновление: температуры достигнуты
    assert h.gcodes[-1] == "G28\nBED_MESH_CALIBRATE"  # G28, хотя оси в home
    h.sent.clear()
    h.press((PAGE, 27))
    assert 'wait.t1.txt="Probing mesh..."' in h.sent
    assert "vis bcancel,0" in h.sent
    assert "vis bestop,1" in h.sent
    assert "tsave.en=1" not in h.sent
    h.finish()
    assert h.sent[-1] == "page mesh"
    h.press((PAGE, 61), (SHARED, 4))
    confirm(h, 1)  # Save as default
    assert h.sent[-1] == "page wait"
    assert h.gcodes[-1] == "BED_MESH_PROFILE SAVE=default\nSAVE_CONFIG"
    h.sent.clear()
    h.press((PAGE, 27))
    assert 'wait.t1.txt="Saving.\\rKlipper restarts..."' in h.sent
    assert "vis bestop,0" in h.sent
    assert h.sent.count("tsave.en=1") == 1
    h.screen.refresh()
    assert h.sent.count("tsave.en=1") == 1  # таймер не перезапускается


def probing_mesh() -> Harness:
    """Снятие карты без прогрева, экран показал wait."""
    h = on_page(61)
    h.press((SHARED, 2))
    confirm(h, 2)  # No heat
    h.press((PAGE, 27))
    return h


def test_stop_probing():
    h = probing_mesh()
    stopped: list[str] = []
    h.screen.webhook = stopped.append
    h.press((SHARED, 2))
    assert stopped == []  # сначала подтверждение
    confirm(h, 1)
    assert stopped == ["emergency_stop"]
    h.screen.update_status({"webhooks": {"state": "shutdown"}})
    h.screen.show_shutdown("Shutdown due to webhooks request")
    h.finish("Shutdown due to webhooks request", index=0)
    assert h.screen.error_restart  # ошибка скрипта не прячет кнопки перезапуска


def test_stop_declined():
    h = probing_mesh()
    h.press((SHARED, 2))
    confirm(h, 2)
    assert h.sent[-1] == "page 27"
    h.sent.clear()
    h.press((PAGE, 27))
    assert 'wait.t1.txt="Probing mesh..."' in h.sent
    assert "vis bestop,1" in h.sent


def test_heated_while_confirming_stop():
    h = heat_for_mesh()
    h.press((SHARED, 2), (PAGE, 12))  # открыт вопрос E-stop
    h.sent.clear()
    h.screen.update_status(
        {"extruder": {"temperature": 140.0}, "heater_bed": {"temperature": 60.0}}
    )
    assert h.gcodes[-1] == "G28\nBED_MESH_CALIBRATE"
    assert "page wait" not in h.sent  # вопрос не закрывается под пальцем


def test_probe_out_of_bed():
    h = probing_mesh()
    h.finish("Move out of range: 300.000 0.000 5.000")
    assert h.sent[-1] == "page error"
    h.press((PAGE, 69))
    assert "vis b1,0" in h.sent
    assert "vis b4,1" in h.sent


def test_save_config_rejected():
    h = on_page(64)
    h.screen.save_config("Save PID?")
    confirm(h, 1)
    assert h.sent[-1] == "page wait"
    h.finish("SAVE_CONFIG section 'extruder' conflicts with included value")
    assert h.sent[-1] == "page error"
    assert not h.screen.error_restart


def test_cancel_while_heating():
    h = heat_for_mesh()
    h.press((SHARED, 1))  # Cancel на wait
    assert h.gcodes[-1] == "TURN_OFF_HEATERS"
    assert h.sent[-1] == "page mesh"
    h.screen.update_status(
        {"extruder": {"temperature": 140.0}, "heater_bed": {"temperature": 60.0}}
    )
    h.press((PAGE, 61))
    assert not any("BED_MESH_CALIBRATE" in g for g in h.gcodes)


def test_calibrate_while_printing():
    h = on_page(61, state="printing")
    h.press((SHARED, 2))
    assert h.gcodes == []
    h.press((PAGE, 12))
    assert 'dialog.ttitle.txt="Not available while printing"' in h.sent


def test_zprobe_and_save():
    h = on_page(62)
    h.press((SHARED, 1))
    h.screen.update_status({"manual_probe": {"is_active": True, "z_position": 2.0}})
    h.press((SHARED, 8), (SHARED, 11), (SHARED, 11), (SHARED, 12))
    h.finish()  # ACCEPT выполнен
    confirm(h, 1)  # Save
    assert h.gcodes == [
        "G28\nPROBE_CALIBRATE",
        "TESTZ Z=-0.1",
        "TESTZ Z=-0.1",
        "ACCEPT",
        "SAVE_CONFIG",
    ]


def test_zprobe_smallest_step():
    h = on_page(62, manual_probe={"is_active": True, "z_position": 1.0})
    assert f"zprobe.bs2.bco={BLUE}" in h.sent  # по умолчанию 0.1
    h.press((SHARED, 14), (SHARED, 10))
    assert h.gcodes == ["TESTZ Z=+0.001"]
    assert f"zprobe.bs0.bco={BLUE}" in h.sent


def test_zprobe_left_page():
    h = on_page(62, manual_probe={"is_active": True, "z_position": 1.0})
    assert 'zprobe.tz.txt="1.000"' in h.sent
    h.press((SHARED, 0))
    assert h.gcodes == ["ABORT"]
    assert h.sent[-1] == "page calib"


TILT = {"screws_tilt_adjust": {"horizontal_move_z": 5.0}}


def test_one_screw_far_off():
    results = {
        "screw1": {
            "name": "far left",
            "sign": "CW",
            "adjust": "00:03",
            "is_base": False,
        },
        "screw2": {
            "name": "close left",
            "sign": "CW",
            "adjust": "00:00",
            "is_base": True,
        },
        "screw3": {
            "name": "close right",
            "sign": "CCW",
            "adjust": "00:02",
            "is_base": False,
        },
        "screw4": {
            "name": "far right",
            "sign": "CW",
            "adjust": "00:20",
            "is_base": False,
        },
    }
    h = on_page(
        63, settings={**SETTINGS, **TILT}, screws_tilt_adjust={"results": results}
    )
    assert 'screws.ts2.txt="far right\\rCW 00:20"' in h.sent
    assert f"screws.ts2.bco={RED}" in h.sent
    assert f"screws.ts1.bco={GREEN}" in h.sent
    assert 'screws.ts3.txt="close left\\rbase"' in h.sent
    assert "vis badj,0" in h.sent


def test_screw_warn_threshold():
    results = {
        "screw1": {
            "name": "far left",
            "sign": "CW",
            "adjust": "00:10",
            "is_base": False,
        }
    }
    h = on_page(
        63, settings={**SETTINGS, **TILT}, screws_tilt_adjust={"results": results}
    )
    assert f"screws.ts1.bco={AMBER}" in h.sent


def test_measure_homes_even_if_homed():
    h = on_page(63, settings={**SETTINGS, **TILT})  # HOMED: homed_axes = xyz
    h.press((SHARED, 1))
    assert h.gcodes == ["G28\nSCREWS_TILT_CALCULATE"]
    h.press((PAGE, 27))
    assert "vis bestop,1" in h.sent
    h.finish()
    assert h.sent[-1] == "page screws"


def test_no_screws_tilt_section():
    h = on_page(63)
    h.sent.clear()
    h.press((SHARED, 1))
    assert h.gcodes == []
    assert h.sent == [
        'screws.thint.txt="Add [include\\rneptune3-screen.cfg]'
        '\\rto printer.cfg for Measure"'
    ]


BED_SCREWS = {
    "bed_screws": {
        "screw1": "28,198",
        "screw1_name": "far left",
        "screw2": "28,28",
        "screw2_name": "close left",
        "screw3": "180,28",
        "screw3_name": "close right",
        "screw4": "180,198",
        "screw4_name": "far right",
    }
}


def test_paper_pass():
    h = on_page(63, settings={**SETTINGS, **BED_SCREWS})
    h.press((SHARED, 2))
    assert (
        'screws.tstate.txt="Adjust far left: turn, then\\rAdjusted or Accept"' in h.sent
    )
    h.press((SHARED, 4))
    assert (
        'screws.tstate.txt="Adjust close left: turn, then\\rAdjusted or Accept"'
        in h.sent
    )
    h.press((SHARED, 4), (SHARED, 4), (SHARED, 4))
    assert h.gcodes == ["G28\nBED_SCREWS_ADJUST"] + ["ACCEPT"] * 4
    assert not h.screen.screws_manual
    assert h.sent[-3:-1] == [
        "vis babort,0",
        'screws.tstate.txt="Wait 5 s after turning before\\rMeasure"',
    ]


def test_pid_nozzle():
    h = on_page(64)
    assert "vis bsave,0" in h.sent
    h.press((SHARED, 1), (SHARED, 10), (SHARED, 10), (SHARED, 3))
    assert h.gcodes == ["PID_CALIBRATE HEATER=extruder TARGET=220"]
    h.finish()
    assert "vis bsave,1" in h.sent
    h.press((SHARED, 4))
    confirm(h, 1)
    assert h.gcodes[-1] == "SAVE_CONFIG"


def test_pid_not_while_printing():
    h = on_page(64, state="printing")
    h.press((SHARED, 3))
    assert h.gcodes == []
