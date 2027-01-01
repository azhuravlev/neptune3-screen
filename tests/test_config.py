import re
from pathlib import Path

from neptune3_screen.config import MACRO_ICONS, Config, load_config


def test_no_file(tmp_path):
    assert load_config(tmp_path / "neptune3-screen.conf") == Config()


def test_full_file(tmp_path):
    path = tmp_path / "neptune3-screen.conf"
    path.write_text(
        "[screen]\n"
        "favorite_macros: LOAD_FILAMENT, UNLOAD_FILAMENT ,PRINT_START\n"
        "moonraker: http://192.168.8.191:7125\n"
        "\n"
        "[position park]\n"
        "x: 117\n"
        "y: 220\n"
        "z: 60\n"
        "\n"
        "[position front]\n"
        "y: 10\n"
        "\n"
        "[screws]\n"
        "ok_minutes: 3\n"
        "warn_minutes: 10\n"
    )
    config = load_config(path)
    assert config.favorite_macros == ["LOAD_FILAMENT", "UNLOAD_FILAMENT", "PRINT_START"]
    assert config.moonraker == "http://192.168.8.191:7125"
    assert config.positions == {
        "park": {"x": 117.0, "y": 220.0, "z": 60.0},
        "front": {"y": 10.0},
    }
    assert (config.screws_ok_minutes, config.screws_warn_minutes) == (3.0, 10.0)


def test_error_in_file(tmp_path, caplog):
    path = tmp_path / "neptune3-screen.conf"
    path.write_text(
        "[position park]\n"
        "x: abc\n"
        "y: 220\n"
        "\n"
        "[position wipe]\n"
        "x: 5\n"
        "\n"
        "[screws]\n"
        "warn_minutes: soon\n"
    )
    config = load_config(path)
    assert f"{path}:2 [position park] x: not a number 'abc'" in caplog.text
    assert f"{path}:9 [screws] warn_minutes" in caplog.text
    assert config.positions == {"wipe": {"x": 5.0}}
    assert config.screws_warn_minutes == 15.0


def test_macro_icons(tmp_path, caplog):
    path = tmp_path / "neptune3-screen-service.conf"
    path.write_text(
        "[screen]\nfavorite_macros: LOAD_FILAMENT:load, CLEAN_NOZZLE, PARK:prak\n"
    )
    config = load_config(path)
    assert config.favorite_macros == ["LOAD_FILAMENT", "CLEAN_NOZZLE", "PARK"]
    assert config.macro_icons == {"LOAD_FILAMENT": MACRO_ICONS["load"]}
    assert f"{path}:2 [screen] favorite_macros: unknown icon 'prak' for PARK" in (
        caplog.text
    )


def test_readme_icons_match_firmware_set(tmp_path, caplog):
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    line = next(s for s in readme.splitlines() if s.startswith("favorite_macros:"))
    path = tmp_path / "service.conf"
    path.write_text(f"[screen]\n{line}\n")
    config = load_config(path)
    assert "unknown icon" not in caplog.text
    assert len(config.macro_icons) == line.count(":") - 1
    listed = readme.split("Иконки прошивки:")[1].split(".")[0]
    assert set(re.findall(r"`(\w+)`", listed)) == set(MACRO_ICONS)


def test_broken_file_uses_defaults(tmp_path, caplog):
    path = tmp_path / "neptune3-screen.conf"
    path.write_text("favorite_macros: X\n")  # нет заголовка секции
    assert load_config(path) == Config()
    assert "using defaults" in caplog.text
