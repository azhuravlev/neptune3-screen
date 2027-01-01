"""Файлы, askprint и история (сценарии screen-controls, группа 5)."""

import os
from datetime import datetime

from harness import Harness
from neptune3_screen.core import RED
from neptune3_screen.printing import PREVIEW_COLORS, PREVIEW_SIZE, THUMB_BACKGROUND
from neptune3_screen.thumbs import colpic, scaled_pixels
from test_thumbs import make_png, thumb_block

FILES = 0x5003
SHARED = 0x5008
PAGE = 0x4203
MODIFIED = datetime(2026, 12, 31, 12, 0).timestamp()


def gcode(tmp_path, name: str, text: str = "G1\n", modified: float = MODIFIED):
    folder = tmp_path / "gcodes"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(text)
    os.utime(path, (modified, modified))
    return path


def png_header(size: int, rgba=(255, 0, 0, 255)) -> str:
    """Заголовок Orca с PNG-миниатюрой size×size."""
    return "\n".join([*thumb_block(size, rgba), ""])


def colpic_of(size: int, rgba) -> str:
    png = make_png(size, size, [rgba] * size * size)
    pixels = scaled_pixels(png, PREVIEW_SIZE, THUMB_BACKGROUND)
    return colpic(pixels, PREVIEW_SIZE, PREVIEW_SIZE, PREVIEW_COLORS)


def files_page(tmp_path) -> Harness:
    (tmp_path / "gcodes").mkdir(exist_ok=True)
    h = Harness(tmp_path).boot()
    h.press((0x5001, 4), (PAGE, 2))
    h.run_spawned()
    return h


def test_twelve_files(tmp_path):
    for i in range(12):  # file0 самый старый
        gcode(tmp_path, f"file{i}.gcode", modified=MODIFIED - (12 - i) * 60)
    gcode(tmp_path, "notes.txt")
    h = files_page(tmp_path)
    assert 'files.tn0.txt="file11"' in h.sent
    assert 'files.tn4.txt="file7"' in h.sent
    assert 'files.tpage.txt="1/3"' in h.sent
    h.sent.clear()
    h.press((FILES, 3))
    h.run_spawned()
    assert 'files.tn0.txt="file6"' in h.sent
    assert 'files.tpage.txt="2/3"' in h.sent


def test_metadata_line(tmp_path):
    tail = "; total filament weight [g] : 12.30\n"
    tail += "; estimated printing time (normal mode) = 42m 28s\n"
    gcode(tmp_path, "cube.gcode", "G1\n" + tail)
    h = files_page(tmp_path)  # Moonraker нет
    assert 'files.ti0.txt="42m · 12 g · 31 Dec"' in h.sent
    assert 'files.tn1.txt=""' in h.sent


def test_no_files(tmp_path):
    h = files_page(tmp_path)
    assert 'files.tn0.txt="No files"' in h.sent


def test_row_thumbnail_after_text(tmp_path):
    gcode(tmp_path, "cube.gcode", png_header(48) + "G1\n")
    h = files_page(tmp_path)
    assert h.sent.index('files.tpage.txt="1/1"') < h.sent.index(
        "files.th0.write(files.thv.txt)"
    )
    assert "files.th1.aph=0" in h.sent


def test_start_from_list(tmp_path):
    gcode(tmp_path, "cube.gcode", ";TIME:2548\nG1\n")
    h = files_page(tmp_path)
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
    gcode(tmp_path, "cube.gcode")
    h = files_page(tmp_path)
    h.press((FILES, 10), (PAGE, 18), (0x2198, 0x0A))
    assert h.sent[-1] == "page files"
    h.run_spawned()


def test_orca_png_in_header(tmp_path):
    small = png_header(48, (255, 0, 0, 255))
    gcode(tmp_path, "cube.gcode", small + png_header(300, (0, 255, 0, 255)) + "G1\n")
    h = Harness(tmp_path).boot()
    h.screen.selected = "cube.gcode"
    h.press((0x2198, 1))
    h.sent.clear()
    h.run_spawned()
    colpic = "".join(
        c[len('printpause.va1.txt+="') : -1]
        for c in h.sent
        if c.startswith('printpause.va1.txt+="')
    )
    assert h.sent[-1] == "printpause.cp0.write(printpause.va1.txt)"
    # зелёная 300×300, а не красная 48×48
    assert colpic == colpic_of(300, (0, 255, 0, 255))


def finish_print(h: Harness, name: str, state: str, duration: float) -> None:
    h.screen.now = lambda: datetime.fromtimestamp(MODIFIED)
    h.screen.update_status(
        {"print_stats": {"state": "printing", "filename": name, "print_duration": 0}}
    )
    h.screen.update_status(
        {"print_stats": {"state": state, "print_duration": duration}}
    )
    h.run_spawned()


def test_night_print_cancelled(tmp_path):
    h = files_page(tmp_path)  # Moonraker нет
    finish_print(h, "night.gcode", "cancelled", 3 * 3600)
    h.sent.clear()
    h.press((FILES, 15), (PAGE, 56))
    assert 'history.tn1.txt="night"' in h.sent
    assert 'history.ts1.txt="cancelled"' in h.sent
    assert f"history.ts1.pco={RED}" in h.sent
    assert 'history.ti1.txt="3h 0m · 31 Dec"' in h.sent


def test_history_survives_restart(tmp_path):
    h = files_page(tmp_path)
    finish_print(h, "a.gcode", "complete", 60)
    finish_print(h, "b.gcode", "error", 120)
    h = files_page(tmp_path)  # сервис перезапущен, тот же файл состояния
    h.press((PAGE, 56))
    assert 'history.tn1.txt="b"' in h.sent
    assert 'history.ts1.txt="error"' in h.sent
    assert 'history.tn2.txt="a"' in h.sent
    assert 'history.ts2.txt="completed"' in h.sent


def test_history_keeps_ten(tmp_path):
    h = files_page(tmp_path)
    for i in range(12):
        finish_print(h, f"p{i}.gcode", "complete", 60)
    assert len(h.screen.history) == 10
    assert h.screen.history[0]["filename"] == "p11.gcode"


def test_print_again_from_history(tmp_path):
    gcode(tmp_path, "cube.gcode")
    h = files_page(tmp_path)
    finish_print(h, "cube.gcode", "complete", 60)
    h = files_page(tmp_path)  # после перезапуска print_stats.filename пуст
    assert h.screen.last_file() == "cube.gcode"


def test_history_opens_existing_file(tmp_path):
    h = files_page(tmp_path)
    finish_print(h, "cube.gcode", "complete", 60)
    gcode(tmp_path, "cube.gcode")
    h.press((PAGE, 56))
    h.run_spawned()
    h.press((SHARED, 1))
    assert "page askprint" in h.sent
    h.press((PAGE, 18), (0x2198, 0x0A))
    assert h.sent[-1] == "page history"
    h.run_spawned()
