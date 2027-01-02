import asyncio
import json
import logging

from fake_klippy import FakeKlippy
from harness import Harness
from neptune3_screen.__main__ import parse_args, run
from neptune3_screen.protocol import Console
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
    assert h.sent == []
    assert h.gcodes == []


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


def test_cancel_declined():
    h = Harness().boot("printing")
    h.press((0x1008, 0xF0))
    assert h.sent == ["page printpause"]
    assert h.gcodes == []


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


# Печать файла и превью


def make_gcodes(tmp_path, *names):
    directory = tmp_path / "gcodes"
    directory.mkdir()
    for name, content in names:
        (directory / name).write_text(content)
    return directory


def selected(tmp_path, *names, **status) -> Harness:
    """Файл выбран (askprint открыт): его миниатюра уходит в va1."""
    make_gcodes(tmp_path, *names)
    h = Harness(tmp_path).boot(**status)
    h.screen.selected = names[0][0]
    path = h.screen.gcodes_dir / names[0][0]
    h.screen.spawn(h.screen.preview(path, "askprint.cp0"))
    return h


def test_print_selected_file(tmp_path):
    h = selected(tmp_path, ("cube.gcode", "G1\n"))
    h.press((0x2198, 1))
    assert h.gcodes == ["M220 S100", 'SDCARD_PRINT_FILE FILENAME="cube.gcode"']
    assert "page printpause" in h.sent
    assert 'printpause.printvalue.txt="0%"' in h.sent
    assert h.sent[-1] == "restFlag2=0"
    h.run_spawned()


def test_no_filament_blocks_print(tmp_path):
    sensor = {"enabled": True, "filament_detected": False}
    h = selected(
        tmp_path,
        ("cube.gcode", "G1\n"),
        **{"filament_switch_sensor filament_sensor": sensor},
    )
    h.sent.clear()
    h.press((0x2198, 1))
    assert h.sent == ["page nofilament"]
    assert h.gcodes == []
    h.run_spawned()


def test_preview_without_thumbnail(tmp_path):
    h = selected(tmp_path, ("cube.gcode", "G1\n"))
    h.press((0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    assert h.sent[-2:] == ["printpause.cp0.close()", "printpause.cp0.aph=0"]


def test_preview_with_thumbnail(tmp_path):
    h = selected(tmp_path, ("cube.gcode", ";simage:AAAA\n;;simage:BBBB\nG1\n"))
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
    h = selected(tmp_path, ("cube.gcode", orca_text([300])))
    h.press((0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    data = [c for c in h.sent if c.startswith("printpause.va1.txt+=")]
    assert data
    assert all(len(c) <= len('printpause.va1.txt+=""') + 512 for c in data)
    assert h.sent[-1] == "printpause.cp0.write(printpause.va1.txt)"


# Оси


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
    assert h.sent == ["page autohome"]
    assert h.gcodes == ["G28"]
    h.finish()
    assert h.sent[-1] == "page premove"


# Датчик филамента


def test_filament_check_without_filament():
    sensor = {"enabled": True, "filament_detected": False}
    h = Harness().boot(**{"filament_switch_sensor filament_sensor": sensor})
    h.press((0x105E, 1))
    assert h.sent == ["page nofilament"]


# Пресеты


def test_presets_page_shows_values():
    h = Harness().boot()
    h.press((0x4203, 32))  # tempset сообщила о показе
    assert 'tempset.tv0.txt="200° / 60°"' in h.sent
    assert 'tempset.tv4.txt="140° / 60°"' in h.sent  # LEVEL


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


def test_level_preset_lower_limit(tmp_path):
    h = Harness(tmp_path).boot()
    h.press((0x1032, 17))
    assert h.sent == [
        "tempsetvalue.nozzletemp.val=140",
        "tempsetvalue.bedtemp.val=60",
        "page tempsetvalue",
    ]
    h.press((0x2200, 2))  # ниже 140 нельзя
    assert h.sent[-2] == "tempsetvalue.nozzletemp.val=140"


def test_old_state_file_keeps_level_default(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"presets": [[210, 60]] * 4}))
    h = Harness(tmp_path).boot()
    assert h.screen.presets[0] == [210, 60]
    assert h.screen.presets[4] == [140, 60]


def test_preset_bed_limits():
    h = Harness().boot()
    h.press((0x1032, 16), (0x2201, 2))  # TPU: стол 50, ниже нельзя
    assert h.sent[-1] == "tempsetvalue.bedtemp.val=50"


def test_factory_reset_presets(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"presets": [[250, 70]] * 4}))
    h = Harness(tmp_path).boot()
    h.press((0x1098, 0xF1))
    assert json.loads((tmp_path / "state.json").read_text())["presets"][0] == [200, 60]


# Список макросов


MACROS = [f"gcode_macro M{i}" for i in range(8)] + ["gcode_macro _HIDDEN"]


def test_macros_back_to_where_opened():
    h = Harness().boot()
    h.press((0x5001, 6), (0x4203, 84), (0x5008, 0))
    assert [c for c in h.sent if c.startswith("page ")] == ["page macro", "page main"]
    h.sent.clear()
    h.press((0x4203, 11), (0x5008, 1), (0x4203, 84), (0x5008, 0))
    assert [c for c in h.sent if c.startswith("page ")] == ["page macro", "page set"]


def test_macro_rows_and_paging():
    h = Harness().boot()
    h.screen.set_macros(MACROS)
    h.press((0x5001, 6), (0x4203, 84))
    assert 'macro.tn0.txt="  M0"' in h.sent
    assert 'macro.tn5.txt="  M5"' in h.sent
    assert 'macro.tpage.txt="1/2"' in h.sent
    h.sent.clear()
    h.press((0x5008, 8))  # Next
    assert 'macro.tn0.txt="  M6"' in h.sent
    assert 'macro.tn2.txt=""' in h.sent  # _HIDDEN не показан
    assert 'macro.tpage.txt="2/2"' in h.sent


def test_macro_runs_after_confirm():
    h = Harness().boot()
    h.screen.set_macros(MACROS)
    h.press((0x5001, 6), (0x4203, 84), (0x5008, 2))
    assert h.gcodes == []  # сначала «Run M1?»
    h.press((0x4203, 12), (0x5004, 1))
    assert h.gcodes == ["M1"]


def test_macro_page_text_is_not_gcode():
    # текст с адреса прежней консоли больше не выполняется
    h = Harness().boot()
    h.screen.on_console(Console(0x4201, "G28"))
    assert h.gcodes == []


# Неподдержанные нажатия и ошибки


def test_unknown_touch_logged(caplog):
    h = Harness().boot("printing")
    with caplog.at_level(logging.INFO):
        h.press((0x105F, 1))
    assert "addr=0x105F value=0x1" in caplog.text
    assert h.sent == []
    assert h.gcodes == []


def test_removed_pages_ignored(caplog):
    h = Harness().boot("printing")
    with caplog.at_level(logging.INFO):
        h.press((0x1002, 1), (0x1004, 4), (0x2199, 1), (0x1044, 9))
    assert h.sent == []
    assert h.gcodes == []
    assert caplog.text.count("unsupported touch") == 4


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
