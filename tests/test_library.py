"""Файлы, askprint и история (сценарии screen-controls, группа 5)."""

from datetime import datetime

from harness import Harness
from neptune3_screen.core import RED
from test_printing import FakeMoonraker
from test_thumbs import make_png

FILES = 0x5003
SHARED = 0x5008
PAGE = 0x4203
MODIFIED = datetime(2026, 12, 31, 12, 0).timestamp()


def listing(count: int) -> list[dict]:
    """file0 самый старый, file{count-1} самый новый."""
    return [
        {"path": f"file{i}.gcode", "modified": MODIFIED - (count - i) * 60, "size": 1}
        for i in range(count)
    ]


def files_page(tmp_path, moonraker) -> Harness:
    (tmp_path / "gcodes").mkdir(exist_ok=True)
    h = Harness(tmp_path, moonraker=moonraker).boot()
    h.press((0x5001, 4), (PAGE, 2))
    h.run_spawned()
    return h


def test_twelve_files(tmp_path):
    h = files_page(tmp_path, FakeMoonraker(meta={}, files=listing(12)))
    assert 'files.tn0.txt="file11"' in h.sent
    assert 'files.tn4.txt="file7"' in h.sent
    assert 'files.tpage.txt="1/3"' in h.sent
    h.sent.clear()
    h.press((FILES, 3))
    h.run_spawned()
    assert 'files.tn0.txt="file6"' in h.sent
    assert 'files.tpage.txt="2/3"' in h.sent


def test_metadata_line(tmp_path):
    meta = {"estimated_time": 2548, "filament_weight_total": 12.3, "modified": MODIFIED}
    files = [{"path": "cube.gcode", "modified": MODIFIED, "size": 1}]
    h = files_page(tmp_path, FakeMoonraker(meta=meta, files=files))
    assert 'files.ti0.txt="42m · 12 g · 31 Dec"' in h.sent
    assert 'files.tn1.txt=""' in h.sent


def test_no_files_and_unavailable(tmp_path):
    h = files_page(tmp_path, FakeMoonraker(files=[]))
    assert 'files.tn0.txt="No files"' in h.sent
    h = files_page(tmp_path, None)
    assert 'files.tn0.txt="Moonraker unavailable"' in h.sent


def test_row_thumbnail_after_text(tmp_path):
    thumbs = tmp_path / "gcodes" / ".thumbs"
    thumbs.mkdir(parents=True)
    (thumbs / "cube-48x48.png").write_bytes(
        make_png(48, 48, [(255, 0, 0, 255)] * 48 * 48)
    )
    meta = {
        "modified": MODIFIED,
        "thumbnails": [
            {"width": 48, "height": 48, "relative_path": ".thumbs/cube-48x48.png"}
        ],
    }
    files = [{"path": "cube.gcode", "modified": MODIFIED, "size": 1}]
    h = files_page(tmp_path, FakeMoonraker(meta=meta, files=files))
    assert h.sent.index('files.tpage.txt="1/1"') < h.sent.index(
        "files.th0.write(files.thv.txt)"
    )
    assert "files.th1.aph=0" in h.sent


def test_start_from_list(tmp_path):
    files = [{"path": "cube.gcode", "modified": MODIFIED, "size": 1}]
    moonraker = FakeMoonraker(meta={"estimated_time": 2548}, files=files)
    h = files_page(tmp_path, moonraker)
    (tmp_path / "gcodes" / "cube.gcode").write_text("G1\n")
    h.sent.clear()
    h.press((FILES, 10))
    assert h.sent[:3] == [
        'askprint.t0.txt="cube"',
        'askprint.tinfo.txt=""',
        "page askprint",
    ]
    h.press((PAGE, 18))
    h.run_spawned()
    assert 'askprint.tinfo.txt="42m"' in h.sent
    h.press((0x2198, 1))
    assert h.gcodes[-1] == 'SDCARD_PRINT_FILE FILENAME="cube.gcode"'
    assert "page printpause" in h.sent
    h.run_spawned()


def test_askprint_cancel_returns_to_list(tmp_path):
    files = [{"path": "cube.gcode", "modified": MODIFIED, "size": 1}]
    h = files_page(tmp_path, FakeMoonraker(meta={}, files=files))
    h.press((FILES, 10), (PAGE, 18), (0x2198, 0x0A))
    assert h.sent[-1] == "page files"
    h.run_spawned()


def test_orca_png_from_metadata(tmp_path):
    thumbs = tmp_path / "gcodes" / ".thumbs"
    thumbs.mkdir(parents=True)
    for size in (48, 300):
        pixels = [(0, 255, 0, 255)] * size * size
        (thumbs / f"cube-{size}x{size}.png").write_bytes(make_png(size, size, pixels))
    (tmp_path / "gcodes" / "cube.gcode").write_text("G1\n")
    meta = {
        "thumbnails": [
            {"width": s, "height": s, "relative_path": f".thumbs/cube-{s}x{s}.png"}
            for s in (48, 300)
        ]
    }
    h = Harness(tmp_path, moonraker=FakeMoonraker(meta=meta)).boot()
    h.screen.selected = "cube.gcode"
    h.press((0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    assert any(c.startswith('printpause.va1.txt+="') for c in h.sent)
    assert h.sent[-1] == "printpause.cp0.write(printpause.va1.txt)"
    assert h.screen.thumb_file("cube.gcode", meta, None) == thumbs / "cube-300x300.png"


def test_night_print_cancelled(tmp_path):
    jobs = [
        {
            "filename": "night.gcode",
            "status": "cancelled",
            "print_duration": 3 * 3600,
            "end_time": MODIFIED,
        }
    ]
    h = files_page(tmp_path, FakeMoonraker(files=[], jobs=jobs))
    h.sent.clear()
    h.press((FILES, 15), (PAGE, 56))
    h.run_spawned()
    assert 'history.tn1.txt="night"' in h.sent
    assert 'history.ts1.txt="cancelled"' in h.sent
    assert f"history.ts1.pco={RED}" in h.sent
    assert 'history.ti1.txt="3h 0m · 31 Dec"' in h.sent


def test_history_opens_existing_file(tmp_path):
    jobs = [{"filename": "cube.gcode", "status": "completed", "print_duration": 60}]
    h = files_page(tmp_path, FakeMoonraker(meta={}, files=[], jobs=jobs))
    (tmp_path / "gcodes" / "cube.gcode").write_text("G1\n")
    h.press((PAGE, 56))
    h.run_spawned()
    h.press((SHARED, 1))
    assert "page askprint" in h.sent
    h.press((PAGE, 18), (0x2198, 0x0A))
    assert h.sent[-1] == "page history"
    h.run_spawned()
