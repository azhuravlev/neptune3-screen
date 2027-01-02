"""Консоль G-кода (сценарии screen-console)."""

from harness import Harness
from neptune3_screen.protocol import Console

PAGE = 0x4203
CONSOLE = 81


def opened(state="standby") -> Harness:
    h = Harness().boot(state)
    h.press((PAGE, 11), (0x5008, 5))
    assert h.sent[-1] == "page console"
    h.press((PAGE, CONSOLE))
    h.run_spawned()
    h.sent.clear()
    return h


def typed(h: Harness, text: str) -> None:
    h.screen.on_console(Console(0x4205, text))


def shown(h: Harness) -> str:
    """Вывод, который экран показывает после последней очистки поля."""
    h.run_spawned()
    last = len(h.sent) - h.sent[::-1].index('console.slt0.txt=""')
    return "".join(
        c.removeprefix('console.slt0.txt+="').removesuffix('"') for c in h.sent[last:]
    )


def test_send_command():
    h = opened()
    typed(h, "BED_MESH_PROFILE LOAD=default")
    assert h.gcodes == ["BED_MESH_PROFILE LOAD=default"]
    h.run_spawned()


def test_empty_line():
    h = opened()
    typed(h, "  ")
    assert h.gcodes == []


def test_klipper_answer_above_command():
    h = opened()
    typed(h, "GET_POSITION")
    h.screen.on_gcode_output("// mcu: x:0\n// stepper: y:1")
    assert shown(h) == "mcu: x:0\\rstepper: y:1\\r> GET_POSITION"


def test_error_keeps_console_open():
    h = opened()
    typed(h, "FOO")
    h.screen.on_gcode_output('!! Unknown command:"FOO"')
    h.finish('Unknown command:"FOO"')
    assert shown(h).startswith("!! Unknown command:'FOO'")
    assert "page error" not in h.sent


def test_answer_while_closed():
    h = Harness().boot()
    h.press((PAGE, 1))
    h.screen.on_gcode_output("echo: done")
    h.run_spawned()
    assert not any("console.slt0" in c for c in h.sent)
    h.press((PAGE, CONSOLE))
    assert shown(h) == "done"


def test_temperature_reports_hidden():
    h = opened()
    h.screen.on_gcode_output("B:24.0 /0.0 T0:25.0 /0.0")
    assert h.spawned == []


def test_long_output_keeps_new_lines():
    h = opened()
    for i in range(60):
        h.screen.on_gcode_output(f"// line {i} " + "x" * 20)
    text = shown(h)
    assert text.startswith("line 59 ")
    assert len(text.encode()) <= 1000
    assert len(h.screen.console_log) == 50


def test_text_accepted_only_on_console():
    h = opened()
    h.press((PAGE, 1))
    typed(h, "G28")
    h.press((PAGE, CONSOLE))
    h.screen.on_console(Console(0x4201, "G28"))  # адрес прежней консоли
    assert h.gcodes == []
    h.run_spawned()


def test_back_to_settings():
    h = opened()
    h.press((0x5008, 0))
    assert h.sent == ["page set"]
    assert h.gcodes == []


def test_save_config_waits():
    h = opened()
    typed(h, "save_config")
    assert h.gcodes == ["save_config"]
    assert h.sent[-1] == "page wait"
    h.press((PAGE, 27))
    assert "tsave.en=1" in h.sent
    h.run_spawned()


def test_nothing_to_save():
    h = opened()
    h.screen.restart_delay = 0
    typed(h, "SAVE_CONFIG")
    h.press((PAGE, 27))
    h.finish()  # Klipper ответил и не перезапустился
    h.run_spawned()
    assert h.sent[-1] == "page main"


def test_cyrillic_output_in_small_commands():
    h = opened()
    h.screen.on_gcode_output("// " + "слово " * 80)
    h.run_spawned()
    commands = [c for c in h.sent if c.startswith("console.slt0.txt+=")]
    assert len(commands) == 2
    assert all(len(c.encode()) <= 512 + 20 for c in commands)


def test_no_restart_while_printing():
    h = opened("printing")
    typed(h, "FIRMWARE_RESTART")
    assert h.gcodes == []
    h.press((PAGE, 12))
    assert 'dialog.ttitle.txt="Not available while printing"' in h.sent
    h.press((0x5004, 1), (PAGE, CONSOLE))
    typed(h, "M105")
    assert h.gcodes == ["M105"]
    h.run_spawned()
