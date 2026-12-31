import asyncio
import json
import logging
import os

from fake_klippy import FakeKlippy
from harness import Harness
from neptune3_screen.__main__ import parse_args, run
from test_thumbs import orca_text

HOMED = {
    "toolhead": {
        "homed_axes": "xyz",
        "position": [100.0, 100.0, 10.0, 0.0],
        "axis_minimum": [-6.0, 0.0, -2.0, 0.0],
        "axis_maximum": [235.0, 235.0, 280.0, 0.0],
    }
}


# Пауза, продолжение, отмена


def test_pause_from_screen():
    h = Harness().boot("printing")
    h.press((0x100A, 1), (0x100A, 0xF1))
    assert h.sent == ["page pauseconfirm", "page wait"]
    assert h.gcodes == ["PAUSE"]
    h.screen.update_status({"print_stats": {"state": "paused"}})
    assert h.sent[-1] == "page printpause"


def test_pause_without_print():
    h = Harness().boot()
    h.press((0x100A, 1))
    assert h.sent == [] and h.gcodes == []


def test_resume():
    h = Harness().boot("paused")
    h.press((0x100C, 1))
    assert h.sent == ["page wait", "page printpause"]
    assert h.gcodes == ["RESUME"]


def test_cancel_from_screen():
    h = Harness().boot("printing")
    h.press((0x1008, 0xF1))
    assert h.sent == ["page wait"]
    assert h.gcodes == ["CANCEL_PRINT"]
    h.screen.update_status({"print_stats": {"state": "cancelled"}})
    assert h.sent[-1] == "page main"


def test_cancel_from_main_page():
    h = Harness().boot("printing")
    h.press((0x1002, 2))
    assert h.gcodes == ["CANCEL_PRINT"]


def test_cancel_declined():
    h = Harness().boot("printing")
    h.press((0x1008, 0xF0))
    assert h.sent == ["page printpause"] and h.gcodes == []


# Температуры


def test_preheat_pla():
    h = Harness().boot()
    h.press((0x1032, 9))
    assert h.gcodes == [
        "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=200",
        "SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=60",
    ]
    assert h.sent == [
        'pretemp.nozzletemp.txt="25 / 200"',
        'pretemp.bedtemp.txt="24 / 60"',
        'pretemp.nozzle.txt="200"',
        'pretemp.bed.txt="60"',
    ]


def test_preset_from_arguments():
    args = parse_args(["--abs", "250/90"])
    assert args.abs == (250, 90)
    assert args.pla == (200, 60)


def test_cool_bed():
    h = Harness().boot()
    h.press((0x1032, 2))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=0"]
    assert h.sent == ['pretemp.nozzletemp.txt="25 / 0"', 'pretemp.bedtemp.txt="24 / 0"']


def test_cool_down_all():
    h = Harness().boot()
    h.press((0x1030, 0xF1))
    assert h.gcodes == ["TURN_OFF_HEATERS", "M106 S255"]


def test_typed_nozzle_temp_is_byte_swapped():
    h = Harness().boot()
    h.press((0x1034, 0xD700))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=215"]
    assert h.sent == ['pretemp.nozzletemp.txt="25 / 215"']


def test_typed_temp_clamped_to_max():
    h = Harness().boot()
    h.press((0x103A, 0xF401))  # 500
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=110"]


def test_adjust_bed_plus_five():
    h = Harness().boot("printing")
    h.press((0x1030, 3), (0x1030, 6), (0x1030, 8))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=65"]
    assert h.sent == ["adjusttemp.targettemp.val=60", "adjusttemp.targettemp.val=65"]


def test_adjust_steps_accumulate_before_status_update():
    h = Harness().boot("printing")
    h.press((0x1004, 1), (0x1030, 8), (0x1030, 8))
    assert h.gcodes[-1] == "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=20"


def test_adjust_not_below_zero():
    h = Harness().boot("printing")
    h.press((0x1030, 1), (0x1030, 9))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0"]


# Z-offset


def test_lower_nozzle_by_hundredth():
    h = Harness().boot()
    h.press((0x1044, 4), (0x1044, 3))
    assert h.sent[0] == "adjustzoffset.zoffset_value.val=1"
    assert h.gcodes == ["SET_GCODE_OFFSET Z=-0.01"]
    assert h.sent[1:] == ["leveldata.z_offset.val=-1", "adjustzoffset.z_offset.val=-1"]


def test_z_offset_moves_when_homed():
    h = Harness().boot("printing", **HOMED)
    h.press((0x1044, 2))
    assert h.gcodes == ["SET_GCODE_OFFSET Z=0.1 MOVE=1"]


def test_absolute_z_offset():
    h = Harness().boot()
    h.press((0x1026, 0xFFE2))  # -30 -> -0.30
    assert h.gcodes == ["SET_GCODE_OFFSET Z=-0.3"]


def test_open_z_offset_page():
    h = Harness().boot(gcode_move={"homing_origin": [0.0, 0.0, 0.25]})
    h.press((0x1004, 7))
    assert h.sent == [
        "adjustzoffset.zoffset_value.val=2",
        "adjustzoffset.z_offset.val=25",
        "page adjustzoffset",
    ]


def test_leave_calibration_without_saving():
    h = Harness().boot(**HOMED)
    h.press((0x1040, 1))
    assert h.gcodes == ["G1 Z15 F1000"]


def test_leave_calibration_not_homed():
    h = Harness().boot()
    h.press((0x1040, 1))
    assert h.gcodes == []


def test_save_z_offset():
    h = Harness().boot(**HOMED)
    h.press((0x1040, 7))
    assert h.gcodes == ["Z_OFFSET_APPLY_PROBE\nSAVE_CONFIG"]


def test_save_z_offset_refused_while_printing():
    h = Harness().boot("printing")
    h.press((0x1040, 7))
    assert h.gcodes == []


# Файлы и печать


def make_gcodes(tmp_path, *names):
    directory = tmp_path / "gcodes"
    directory.mkdir()
    for i, (name, content) in enumerate(names):
        path = directory / name
        path.write_text(content)
        os.utime(path, (1000 + i, 1000 + i))
    return directory


def test_print_file_from_screen(tmp_path):
    make_gcodes(tmp_path, ("old.gcode", "G1\n"), ("cube.gcode", "G1\n"), ("x.txt", ""))
    h = Harness(tmp_path).boot()
    h.press((0x1002, 1))
    assert h.sent[:3] == [
        'file1.t0.txt="cube"',
        'file1.t1.txt="old"',
        'file1.t2.txt=""',
    ]
    assert h.sent[25] == "page file1"
    h.sent.clear()
    h.press((0x2199, 1))
    assert h.sent == [
        'askprint.t0.txt="cube"',
        'printpause.t0.txt="cube"',
        "page askprint",
    ]
    h.sent.clear()
    h.press((0x2198, 1))
    assert h.gcodes == ["M220 S100", 'SDCARD_PRINT_FILE FILENAME="cube.gcode"']
    assert "page printpause" in h.sent and h.sent[-1] == "restFlag2=0"
    h.run_spawned()


def test_print_button_returns_to_print_page(tmp_path, caplog):
    make_gcodes(tmp_path, ("other.gcode", "G1\n"))
    h = Harness(tmp_path).boot(
        "printing",
        print_stats={
            "state": "printing",
            "filename": "cube.gcode",
            "print_duration": 3900.0,
        },
        virtual_sdcard={"progress": 0.42},
    )
    with caplog.at_level(logging.INFO):
        h.press((0x1002, 1))
    assert h.sent[0] == 'printpause.t0.txt="cube"'
    assert "printpause.printprocess.val=42" in h.sent
    assert 'printpause.printtime.txt="1 h 5 min"' in h.sent
    assert h.sent[-1] == "page printpause"
    assert not any(c.startswith("file1.") for c in h.sent)
    assert "screen page printpause" in caplog.text


def test_empty_file_list(tmp_path):
    h = Harness(tmp_path).boot()
    h.press((0x1002, 1))
    assert h.sent[-1] == "page nosdcard"


def test_no_filament_blocks_print(tmp_path):
    make_gcodes(tmp_path, ("cube.gcode", "G1\n"))
    sensor = {"enabled": True, "filament_detected": False}
    h = Harness(tmp_path).boot(**{"filament_switch_sensor filament_sensor": sensor})
    h.press((0x1002, 1), (0x2199, 1))
    h.sent.clear()
    h.press((0x2198, 1))
    assert h.sent == ["page nofilament"] and h.gcodes == []
    h.run_spawned()


def test_preview_without_thumbnail(tmp_path):
    make_gcodes(tmp_path, ("cube.gcode", "G1\n"))
    h = Harness(tmp_path).boot()
    h.press((0x1002, 1), (0x2199, 1), (0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    assert h.sent[-2:] == ["printpause.cp0.close()", "printpause.cp0.aph=0"]


def test_preview_with_thumbnail(tmp_path):
    make_gcodes(tmp_path, ("cube.gcode", ";simage:AAAA\n;;simage:BBBB\nG1\n"))
    h = Harness(tmp_path).boot()
    h.press((0x1002, 1), (0x2199, 1))
    h.sent.clear()
    h.run_spawned()
    assert h.sent == [
        'printpause.va1.txt=""',
        'printpause.va1.txt+="AAAABBBB"',
        "askprint.cp0.close()",
        "askprint.cp0.aph=127",
        "askprint.cp0.write(printpause.va1.txt)",
    ]
    h.press((0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    assert h.sent == [  # va1 уже с этой миниатюрой, повторно не шлём
        "printpause.cp0.close()",
        "printpause.cp0.aph=127",
        "printpause.cp0.write(printpause.va1.txt)",
    ]


def test_preview_from_orca_png(tmp_path):
    make_gcodes(tmp_path, ("cube.gcode", orca_text([300])))
    h = Harness(tmp_path).boot()
    h.press((0x1002, 1), (0x2199, 1), (0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    data = [c for c in h.sent if c.startswith("printpause.va1.txt+=")]
    assert data and all(len(c) <= len('printpause.va1.txt+=""') + 512 for c in data)
    assert h.sent[-1] == "printpause.cp0.write(printpause.va1.txt)"


def list_harness(tmp_path, own=True):
    make_gcodes(tmp_path, ("plain.gcode", "G1\n"), ("cube.gcode", orca_text([48, 300])))
    h = Harness(tmp_path).boot()
    if own:
        h.press((0x4202, 1))
    return h


def test_list_thumbnails(tmp_path):
    h = list_harness(tmp_path)
    h.press((0x1002, 1))
    h.sent.clear()
    h.run_spawned()
    assert h.sent[0] == 'file1.thv.txt=""'  # cube.gcode новее, он в первой строке
    assert h.sent[-11:] == [
        "file1.th0.close()",
        "file1.th0.aph=127",
        "file1.th0.write(file1.thv.txt)",
    ] + [
        c
        for row in range(1, 5)
        for c in (f"file1.th{row}.close()", f"file1.th{row}.aph=0")
    ]


def test_list_thumbnails_stock_firmware(tmp_path):
    h = list_harness(tmp_path, own=False)
    h.press((0x1002, 1))
    assert h.spawned == []


def test_list_thumbnails_follow_paging(tmp_path):
    h = list_harness(tmp_path)
    h.press((0x2198, 4))  # «вперёд» на file2
    h.press((0x2198, 3))  # и сразу «назад» на file2 -> file1
    h.run_spawned()
    assert not any(c.startswith("file3.th") for c in h.sent)
    assert "file1.th0.write(file1.thv.txt)" in h.sent


def test_list_back_stops_thumbnails(tmp_path, caplog):
    h = list_harness(tmp_path)
    h.press((0x1002, 1))
    with caplog.at_level(logging.INFO):
        h.press((0x2183, 10))
    h.sent.clear()
    h.run_spawned()
    assert h.sent == [] and "unsupported" not in caplog.text


def test_list_paging_forward(tmp_path):
    h = list_harness(tmp_path)
    h.press((0x2198, 4))  # «вперёд» на file2
    h.run_spawned()
    assert h.sent[-2:] == ["file3.th4.close()", "file3.th4.aph=0"]


def test_print_again(tmp_path):
    h = Harness(tmp_path).boot(
        "complete", print_stats={"state": "complete", "filename": "cube.gcode"}
    )
    h.press((0x100C, 3))
    assert h.gcodes[-1] == 'SDCARD_PRINT_FILE FILENAME="cube.gcode"'
    h.run_spawned()


def test_print_again_while_printing():
    h = Harness().boot("printing")
    h.press((0x100C, 3))
    assert h.sent == ["page filamentresume"] and h.gcodes == []


# Скорость, поток, вентилятор, свет, настройки


def test_speed_up_ten_percent():
    h = Harness().boot("printing", gcode_move={"speed_factor": 1.0})
    h.press((0x1004, 6), (0x1030, 13))
    assert h.gcodes == ["M220 S110"]
    assert h.sent == [
        "adjustspeed.targetspeed.val=100",
        "page adjustspeed",
        "adjustspeed.targetspeed.val=110",
    ]


def test_flow_limited_to_100_300():
    h = Harness().boot("printing", gcode_move={"extrude_factor": 1.0})
    h.press((0x1030, 11), (0x1030, 14))
    assert h.gcodes == ["M221 S100"]


def test_fan_step_and_reset_buttons():
    h = Harness().boot("printing", fan={"speed": 0.0})
    h.press((0x1004, 10))
    assert h.gcodes == ["M106 S255"]
    assert h.sent == ["adjustspeed.targetspeed.val=255"]
    h.press((0x1004, 8))
    assert h.gcodes[-1] == "M220 S100"


def test_print_speed_value():
    h = Harness().boot("printing")
    h.press((0x1006, 150))
    assert h.gcodes == ["M220 S150"]


def test_toggle_fan_in_settings():
    h = Harness().boot(fan={"speed": 0.0})
    h.press((0x103E, 7))
    assert h.gcodes == ["M106 S255"]
    assert h.sent == ["set.va0.val=1"]


def test_light_on():
    h = Harness().boot(**{"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 0.0]]}})
    h.press((0x1004, 4))
    assert h.gcodes == ["SET_LED LED=LED_Light RED=1 GREEN=1 BLUE=1 WHITE=1 SYNC=0"]
    assert h.sent == ["status_led2=1"]
    h.press((0x1044, 8))
    assert h.gcodes[-1] == "SET_LED LED=LED_Light RED=0 GREEN=0 BLUE=0 WHITE=0 SYNC=0"


def test_power_loss_toggle_stays_off(caplog):
    h = Harness().boot()
    h.press((0x105F, 3))
    assert h.sent == ["multiset.plrbutton.val=0"] and h.gcodes == []
    assert "unsupported" not in caplog.text


def test_light_state_on_boot():
    h = Harness()
    h.screen.update_status({"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 1.0]]}})
    asyncio.run(h.screen.boot())
    assert "status_led2=1" in h.sent


def test_light_changed_outside_screen():
    h = Harness().boot(**{"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 1.0]]}})
    h.screen.update_status({"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 0.0]]}})
    assert h.sent == ["status_led2=0"]


def test_settings_pages():
    h = Harness().boot()
    h.press((0x103E, 9), (0x103E, 11), (0x103E, 12))
    assert h.sent == ["page pretemp", "page set", "page warn_rdlevel"]


# Оси и калибровка


def test_move_x_ten():
    h = Harness().boot(**HOMED)
    h.press((0x1046, 3), (0x1048, 1))
    assert h.gcodes == ["G91\nG1 X10 F3000\nG90"]


def test_move_stops_at_limit():
    toolhead = dict(HOMED["toolhead"], position=[230.0, 100.0, 10.0, 0.0])
    h = Harness().boot(toolhead=toolhead)
    h.press((0x1046, 3), (0x1048, 1), (0x1048, 1))
    assert h.gcodes == ["G91\nG1 X5 F3000\nG90"]


def test_move_z_down():
    h = Harness().boot(**HOMED)
    h.press((0x1046, 1), (0x104C, 2))
    assert h.gcodes == ["G91\nG1 Z-0.1 F600\nG90"]


def test_home_all_then_move_page():
    h = Harness().boot()
    h.press((0x1046, 4))
    assert h.sent == ["page autohome"] and h.gcodes == ["G28"]
    h.finish()
    assert h.sent[-1] == "page premove"


def test_motors_off():
    h = Harness().boot()
    h.press((0x103E, 6))
    assert h.gcodes == ["M84"]


def test_leveling_entry():
    h = Harness().boot()
    h.press((0x103E, 1))
    assert h.sent == ["page autohome", "leveling.va1.val=1"]
    assert h.gcodes == ["G28\nG1 Z0 F200"]
    h.finish()
    assert h.sent[2:] == [
        "page leveldata_36",
        "leveling_36.tm0.en=0",
        "leveling.tm0.en=0",
    ]


def test_auto_calibration():
    h = Harness().boot()
    h.press((0x1044, 9))
    # Прогрев по пресету LEVEL перед зондированием
    assert h.gcodes == [
        "M140 S60\nM104 S140\nG28\nM190 S60\nM109 S140\nBED_MESH_CALIBRATE"
    ]
    matrix = [[(y * 6 + x) / 100 for x in range(6)] for y in range(6)]
    h.screen.update_status({"bed_mesh": {"probed_matrix": matrix}})
    h.finish()
    mesh = [c for c in h.sent if c.startswith("leveldata_36.x")]
    assert len(mesh) == 36
    # Первая строка идёт справа налево: точка (0, 0) — поле x5
    assert "leveldata_36.x5.val=0" in mesh and "leveldata_36.x0.val=5" in mesh
    assert h.sent[-1] == "page warn_zoffset"


def test_mesh_sent_on_boot():
    matrix = [[0.1] * 6 for _ in range(6)]
    h = Harness()
    h.screen.update_status({"bed_mesh": {"probed_matrix": matrix}})
    asyncio.run(h.screen.boot())
    assert sum(c.startswith("leveldata_36.x") for c in h.sent) == 36


def test_manual_leveling_point():
    h = Harness().boot(**HOMED)
    h.press((0x1044, 14))
    assert h.gcodes == ["G1 Z3 F600\nG1 X37.5 Y37.5 F8000\nG1 Z0 F200"]
    h.press((0x1044, 19))
    assert h.gcodes[-1] == "G1 Z3 F600\nG1 X197.5 Y37.5 F8000\nG1 Z0 F200"


def test_mesh_clear_save_load():
    h = Harness().boot()
    h.press((0x1044, 20), (0x1044, 21), (0x1040, 2))
    assert h.gcodes == [
        "BED_MESH_CLEAR",
        "BED_MESH_PROFILE SAVE=default\nSAVE_CONFIG",
        "BED_MESH_PROFILE LOAD=default",
    ]


# Филамент


def test_extrude_ten():
    h = Harness().boot(extruder={"can_extrude": True})
    h.press((0x1056, 2))
    assert h.gcodes == ["M83\nG1 E10 F300"]


def test_extrude_cold():
    h = Harness().boot()
    h.press((0x1056, 2))
    assert h.sent == ["page warn2_filament"] and h.gcodes == []


def test_extrude_while_printing():
    h = Harness().boot("printing", extruder={"can_extrude": True})
    h.press((0x1056, 1))
    assert h.sent == ["page warn1_filament"] and h.gcodes == []


def test_filament_length_and_speed():
    h = Harness().boot(extruder={"can_extrude": True})
    h.press((0x1054, 0x3200), (0x1058, 0x5802))  # 50 мм, 600 мм/мин
    assert h.sent == [
        'prefilament.filamentlength.txt="50"',
        'prefilament.filamentspeed.txt="600"',
    ]
    h.press((0x1056, 1))
    assert h.gcodes == ["M83\nG1 E-50 F600"]


def test_heat_for_filament_then_page():
    h = Harness().boot()
    h.press((0x1056, 5))
    assert h.gcodes == ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=200"]
    assert h.sent == ["page heatfilament"]
    h.screen.update_status({"extruder": {"temperature": 196.0}})
    h.sent.clear()
    h.screen.refresh()
    assert "page prefilament" in h.sent


def test_filament_check_without_filament():
    sensor = {"enabled": True, "filament_detected": False}
    h = Harness().boot(**{"filament_switch_sensor filament_sensor": sensor})
    h.press((0x105E, 1))
    assert h.sent == ["page nofilament"]


def test_toggle_filament_sensor():
    sensor = {"enabled": True, "filament_detected": True}
    h = Harness().boot(**{"filament_switch_sensor filament_sensor": sensor})
    h.press((0x103E, 8))
    assert h.gcodes == ["SET_FILAMENT_SENSOR SENSOR=filament_sensor ENABLE=0"]
    assert h.sent == ["set.va1.val=0"]


# Пресеты


def test_edit_and_save_preset(tmp_path):
    h = Harness(tmp_path).boot()
    h.press((0x1032, 13))
    assert h.sent == [
        "tempsetvalue.nozzletemp.val=200",
        "tempsetvalue.bedtemp.val=60",
        "page tempsetvalue",
    ]
    h.press((0x2200, 1), (0x1040, 6))
    assert h.sent[-2] == "tempsetvalue.nozzletemp.val=210"
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["presets"][0] == [210, 60]
    restarted = Harness(tmp_path).boot()
    restarted.press((0x1032, 9))
    assert restarted.gcodes[0] == "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=210"


def test_level_preset_edit_and_calibration(tmp_path):
    h = Harness(tmp_path).boot()
    h.press((0x1032, 17))
    assert h.sent == [
        "tempsetvalue.nozzletemp.val=140",
        "tempsetvalue.bedtemp.val=60",
        "page tempsetvalue",
    ]
    h.press((0x2200, 2))  # ниже 140 нельзя
    assert h.sent[-2] == "tempsetvalue.nozzletemp.val=140"
    h.press((0x2201, 1), (0x1040, 6), (0x1044, 9))
    assert h.gcodes[-1].startswith("M140 S70\nM104 S140\n")


def test_old_state_file_keeps_level_default(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"presets": [[210, 60]] * 4}))
    h = Harness(tmp_path).boot()
    assert h.screen.presets[0] == [210, 60]
    assert h.screen.presets[4] == [140, 60]


def test_advanced_settings_page():
    h = Harness().boot()
    h.press((0x103E, 13))
    assert h.sent == ["multiset.plrbutton.val=0", "page multiset"]


def test_velocity_limit():
    h = Harness().boot(toolhead={"max_velocity": 500.0, "max_accel": 3000.0})
    h.press((0x1030, 15))
    assert h.sent == [
        "speedsetvalue.xaxis.val=500",
        "speedsetvalue.yaxis.val=500",
        "speedsetvalue.zaxis.val=15",
        "speedsetvalue.eaxis.val=50",
    ]
    h.press((0x1030, 21))  # +10 к X
    assert h.gcodes == ["SET_VELOCITY_LIMIT VELOCITY=510"]
    assert h.sent[-4:-2] == [
        "speedsetvalue.xaxis.val=510",
        "speedsetvalue.yaxis.val=510",
    ]


def test_accel_limit_and_readonly_z():
    h = Harness().boot(toolhead={"max_velocity": 500.0, "max_accel": 3000.0})
    h.press((0x1030, 16), (0x1030, 18))  # -100 к Y
    assert h.gcodes == ["SET_VELOCITY_LIMIT ACCEL=2900"]
    h.press((0x1030, 23))  # Z в Klipper на лету не меняется
    assert h.gcodes == ["SET_VELOCITY_LIMIT ACCEL=2900"]
    assert h.sent[-2] == "speedsetvalue.zaxis.val=100"


def test_extruder_steps():
    h = Harness().boot()
    h.press((0x1056, 11))
    assert h.sent == ["motorsetvalue.motorvalue.val=407"]  # 200*16/7.866
    h.press((0x1056, 12))
    assert h.gcodes == [
        "SET_EXTRUDER_ROTATION_DISTANCE EXTRUDER=extruder DISTANCE=7.6773"
    ]
    assert h.sent[-1] == "motorsetvalue.motorvalue.val=417"


def test_preset_bed_limits():
    h = Harness().boot()
    h.press((0x1032, 16), (0x2201, 2))  # TPU: стол 50, ниже нельзя
    assert h.sent[-1] == "tempsetvalue.bedtemp.val=50"


def test_factory_reset_presets(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"presets": [[250, 70]] * 4}))
    h = Harness(tmp_path).boot()
    h.press((0x1098, 0xF1))
    assert json.loads((tmp_path / "state.json").read_text())["presets"][0] == [200, 60]


# Неподдержанные нажатия и ошибки


# Консоль (прошивка KlipperLCD)


def test_console_back_while_printing():
    # «Назад» на консоли — нажатие 0x4201 = 1, а не текст
    h = Harness().boot("printing")
    h.press((0x4201, 1))
    assert h.sent == ["page printpause"]


def test_console_back_idle():
    h = Harness().boot()
    h.press((0x4201, 1))
    assert h.sent == ["page main"]


def test_unknown_touch_logged(caplog):
    h = Harness().boot("printing")
    with caplog.at_level(logging.INFO):
        h.press((0x105F, 1))
    assert "addr=0x105F value=0x1" in caplog.text
    assert h.sent == [] and h.gcodes == []


def test_rejected_gcode_logged_and_service_continues(tmp_path, caplog):
    async def main():
        fake = FakeKlippy(
            str(tmp_path / "k.sock"),
            {"webhooks": {"state": "ready"}, "print_stats": {"state": "printing"}},
        )
        fake.gcode_errors.add("PAUSE")
        await fake.start()
        service = asyncio.create_task(
            run(fake.path, "screen", retry_delay=0.01, boot_step_delay=0)
        )
        try:
            await fake.wait_for(lambda: "page main" in fake.commands)
            fake.touch(bytes.fromhex("5aa50683100a0100f1"))
            await fake.wait_for(lambda: "PAUSE" in fake.gcodes)
            fake.touch(bytes.fromhex("5aa50683100a010001"))
            await fake.wait_for(lambda: "page pauseconfirm" in fake.commands)
            assert fake.connections == 1
        finally:
            service.cancel()
            fake.close()

    with caplog.at_level(logging.WARNING):
        asyncio.run(main())
    assert "gcode 'PAUSE' failed: rejected" in caplog.text
