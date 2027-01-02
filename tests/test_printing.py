from datetime import datetime

from harness import Harness
from neptune3_screen.core import BLUE

META = {
    "estimated_time": 2548,
    "layer_height": 0.2,
    "first_layer_height": 0.2,
    "layer_count": 218,
}


class FakeMoonraker:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def server_info(self) -> dict:
        return {"warnings": []}

    async def reboot(self) -> None:
        self.calls.append("reboot")


def fake_metadata(h: Harness, meta: dict) -> list[str]:
    """Подменить чтение метаданных файла; вернуть список прочитанных имён."""
    asked: list[str] = []

    def read(path):
        asked.append(path.name)
        return dict(meta)

    h.screen.read_metadata = read
    return asked


def printing(meta: dict | None = META, **status) -> Harness:
    """Печать cube.gcode началась после загрузки; метаданные взяты, страница видна."""
    h = Harness().boot()
    fake_metadata(h, meta or {})
    h.screen.now = lambda: datetime(2026, 12, 31, 14, 0)
    h.screen.update_status(
        {
            "print_stats": {
                "state": "printing",
                "filename": "cube.gcode",
                "print_duration": 60.0,  # экструзия уже идёт
            },
            **status,
        }
    )
    h.run_spawned()
    h.press((0x4203, 19))
    h.sent.clear()
    return h


def layer_shown(h: Harness) -> str:
    h.sent.clear()
    h.screen.show_print_page()
    return next(c for c in h.sent if c.startswith("printpause.tlayer.txt="))


def test_printing():
    h = printing(
        print_stats={
            "state": "printing",
            "filename": "cube.gcode",
            "print_duration": 1800.0,
            "info": {"current_layer": 57, "total_layer": 218},
        },
        virtual_sdcard={"progress": 0.42},
        gcode_move={
            "speed_factor": 1.0,
            "extrude_factor": 0.95,
            "gcode_position": [10.0, 20.0, 11.4, 0.0],
        },
        fan={"speed": 1.0},
    )
    h.screen.refresh()
    assert "printpause.printprocess.val=42" in h.sent
    assert 'printpause.printvalue.txt="42%"' in h.sent
    assert 'printpause.printtime.txt="left 0:12 · until 14:12"' in h.sent
    assert 'printpause.tlayer.txt="layer 57/218 · Z 11.4"' in h.sent
    assert 'printpause.nozzletemp.txt="25°"' in h.sent  # текущая крупно
    assert 'printpause.nozzlet.txt="» 0"' in h.sent  # цель мелко
    assert 'printpause.bedt.txt="» 60"' in h.sent
    assert 'printpause.tspeed.txt="S 100% \\rF 95% "' in h.sent
    assert 'printpause.tfan.txt="100% "' in h.sent
    assert 'printpause.tstatus.txt="Printing 42%\\r· 0:12"' in h.sent
    assert f"printpause.tstatus.bco={BLUE}" in h.sent


def percent_at(position: int, **bounds: int) -> str:
    """Процент для файла в 1 000 000 байт; progress Klipper — по всему файлу."""
    card = {"progress": position / 1_000_000, "file_position": position}
    h = printing(meta={**META, **bounds}, virtual_sdcard=card)
    h.screen.refresh()
    field = "printpause.printvalue.txt="
    return next(c for c in h.sent if c.startswith(field)).removeprefix(field)


def test_percent_ignores_slicer_comments():
    bounds = {"gcode_start": 50_000, "gcode_end": 950_000}
    assert percent_at(941_000, **bounds) == '"99%"'  # конфиг в конце файла
    assert percent_at(500_000, **bounds) == '"50%"'
    assert percent_at(30_000, **bounds) == '"0%"'  # ещё миниатюры
    assert percent_at(950_000, **bounds) == '"100%"'


def test_percent_without_bounds():
    assert percent_at(420_000) == '"42%"'
    assert percent_at(290_000) == '"29%"'  # 0.29 * 100 = 28.999…


def test_percent_is_100_when_complete():
    h = printing(virtual_sdcard={"progress": 0.97})
    h.screen.update_status({"print_stats": {"state": "complete"}})
    assert h.screen.progress() == 100
    h.run_spawned()


def test_finish_page_keeps_result_after_reset():
    h = printing()
    h.screen.update_status({"print_stats": {"state": "complete"}})
    h.press((0x4203, 24))
    h.sent.clear()
    h.screen.update_status({"print_stats": {"state": "standby", "print_duration": 0.0}})
    h.screen.refresh()
    assert not any(c.startswith("printfinish.") for c in h.sent)
    h.run_spawned()


def test_light_on_print_page():
    light = "led LED_Light"
    h = printing(**{light: {"color_data": [[1.0, 1.0, 1.0, 1.0]]}})
    h.press((0x4203, 19))
    assert "printpause.led2.pic=288" in h.sent
    h.press((0x5002, 7))
    assert h.sent[-1] == "printpause.led2.pic=289"
    h.screen.update_status({light: {"color_data": [[1.0, 1.0, 1.0, 1.0]]}})
    h.sent.clear()
    h.screen.refresh()
    assert "printpause.led2.pic=288" in h.sent


def test_slicer_did_not_set_layer():
    h = printing(gcode_move={"gcode_position": [0.0, 0.0, 2.0, 0.0]})
    h.screen.refresh()
    h.time = 2.5
    h.screen.refresh()
    assert layer_shown(h) == 'printpause.tlayer.txt="layer 10/218 · Z 2.0"'


def at_layer_10() -> Harness:
    h = printing(gcode_move={"gcode_position": [0.0, 0.0, 2.0, 0.0]})
    h.screen.refresh()
    h.time = 2.0
    h.screen.refresh()
    assert h.screen.layer == 10
    return h


def move_z(h: Harness, z: float, t: float) -> None:
    h.screen.update_status({"gcode_move": {"gcode_position": [0.0, 0.0, z, 0.0]}})
    h.time = t
    h.screen.refresh()


def test_z_hop_on_travel():
    h = at_layer_10()
    move_z(h, 2.4, 4.0)  # опрос попал на подъём сопла
    move_z(h, 2.0, 6.0)
    move_z(h, 2.0, 8.0)
    assert h.screen.layer == 10


def test_next_layer():
    h = at_layer_10()
    move_z(h, 2.2, 4.0)
    assert h.screen.layer == 10
    move_z(h, 2.2, 6.0)
    assert h.screen.layer == 11


def test_no_layer_before_first_extrusion():
    # стартовый G-код поднял сопло, экструзии ещё не было
    h = printing(gcode_move={"gcode_position": [0.0, 0.0, 10.5, 0.0]})
    h.screen.update_status({"print_stats": {"print_duration": 0.0}})
    h.screen.refresh()
    h.time = 2.5
    h.screen.refresh()
    assert h.screen.layer == 0


def test_layer_never_goes_down():
    h = at_layer_10()
    move_z(h, 1.0, 4.0)
    move_z(h, 1.0, 6.0)
    assert h.screen.layer == 10


def test_screen_requested_print_data():
    h = printing(virtual_sdcard={"progress": 0.42})
    h.press((0x4203, 19))
    assert "printpause.printprocess.val=42" in h.sent


def test_print_data_not_sent_elsewhere():
    h = printing()
    h.press((0x4203, 1))
    h.sent.clear()
    h.screen.refresh()
    assert not any(c.startswith("printpause.") for c in h.sent)


def test_print_started_from_mainsail():
    h = Harness().boot()
    asked = fake_metadata(h, META)
    h.screen.update_status(
        {"print_stats": {"state": "printing", "filename": 'cube "v2".gcode'}}
    )
    assert h.sent == [
        "printpause.t0.txt=\"cube 'v2'\"",
        "dim=multiset.h0.val",
        "page printpause",
    ]
    h.sent.clear()
    h.run_spawned()
    assert asked == ['cube "v2".gcode']
    assert h.sent[-2:] == ["printpause.cp0.close()", "printpause.cp0.aph=0"]


def test_no_slicer_time_uses_progress():
    h = printing(
        meta=None,
        print_stats={
            "state": "printing",
            "filename": "cube.gcode",
            "print_duration": 1800.0,
        },
        virtual_sdcard={"progress": 0.5},
    )
    h.screen.refresh()
    assert 'printpause.printtime.txt="left 0:30 · until 14:30"' in h.sent


def test_paused_shows_resume():
    h = printing()
    h.screen.update_status({"print_stats": {"state": "paused"}})
    h.sent.clear()
    h.screen.refresh()
    assert "printpause.p0.pic=210" in h.sent
    assert 'printpause.tpause.txt="Resume"' in h.sent


def test_print_complete():
    h = printing()
    h.screen.update_status(
        {"print_stats": {"state": "complete", "print_duration": 2520.0}}
    )
    assert h.sent == [
        'printfinish.t0.txt="cube"',
        'printfinish.t4.txt="100% · 42m"',
        "page printfinish",
    ]
    h.run_spawned()  # история для Print again


def test_print_again_and_home_on_finish(tmp_path):
    (tmp_path / "gcodes").mkdir()
    (tmp_path / "gcodes" / "cube.gcode").write_text("G1\n")
    h = Harness(tmp_path).boot(
        "complete", print_stats={"state": "complete", "filename": "cube.gcode"}
    )
    h.press((0x4203, 24))
    assert 'printfinish.t0.txt="cube"' in h.sent
    h.sent.clear()
    h.press((0x5002, 11))
    assert h.sent == [
        'askprint.t0.txt="cube"',
        'askprint.tinfo.txt=""',
        "page askprint",
    ]
    h.press((0x5002, 12))
    assert h.sent[-1] == "page main"
    h.run_spawned()


def test_print_page_home_and_light():
    h = printing(**{"led LED_Light": {"color_data": [[0.0, 0.0, 0.0, 0.0]]}})
    h.press((0x5002, 7), (0x5002, 1))
    assert h.gcodes[-1].startswith("SET_LED LED=LED_Light RED=1")
    assert h.sent[-1] == "page main"


def test_left_alone_shows_saver():
    h = printing(
        print_stats={
            "state": "printing",
            "filename": "cube.gcode",
            "print_duration": 1800.0,
            "info": {"current_layer": 57, "total_layer": 218},
        },
        virtual_sdcard={"progress": 0.42},
    )
    h.screen.refresh()  # слой из print_stats.info
    h.sent.clear()
    h.press((0x4203, 23))  # таймер гашения открыл saver
    assert h.sent == [
        'saver.tpct.txt="42%"',
        'saver.tuntil.txt="until 14:12"',
        'saver.tlayer.txt="layer 57/218"',
    ]  # миниатюра уже в va1, повторно не передаётся


def test_saver_updates_every_ten_seconds():
    h = printing()
    h.press((0x4203, 23))
    h.sent.clear()
    h.time = 4.0
    h.screen.refresh()
    assert not any(c.startswith("saver.") for c in h.sent)
    h.time = 10.0
    h.screen.refresh()
    assert any(c.startswith("saver.tpct") for c in h.sent)


def test_print_cancelled():
    h = printing()
    h.screen.update_status({"print_stats": {"state": "cancelled"}})
    assert h.sent == ["page main"]
    h.run_spawned()


def test_resume_is_not_a_new_print():
    h = printing()
    h.screen.update_status({"print_stats": {"state": "paused"}})
    h.sent.clear()
    h.screen.update_status({"print_stats": {"state": "printing"}})
    assert h.sent == []


def test_long_file_name_truncated():
    h = Harness().boot()
    h.screen.update_status({"print_stats": {"state": "printing", "filename": "a" * 50}})
    assert h.sent[0] == f'printpause.t0.txt="{"a" * 37}.."'
    h.run_spawned()
