"""Перенос по словам и сверка его таблиц с исходником прошивки (screen-messages)."""

import re
from pathlib import Path

import pytest

from neptune3_screen.wrap import FIELDS, LARGE, SMALL, Field, fit, measure, wrap

FIRMWARE = Path(__file__).parents[1] / "firmware" / "src"
needs_firmware = pytest.mark.skipif(
    not FIRMWARE.is_dir(), reason="нет каталога firmware/"
)
# isbr=1, но сервис их не переносит: постоянный текст и «S 100% \rF 95%»
FIXED = {"tempset.thint", "printpause.tspeed"}


def words(text: str) -> list[str]:
    return text.replace("\\r", " ").split()


def test_emergency_stop_text():
    text = "Motors and heaters stop at once. To go on, press Firmware restart."
    shown = fit(text, FIELDS["dialog.ttext"])
    assert shown.count("\\r") == 2
    assert words(shown) == text.split()


def test_cyrillic_text():
    text = "Установите пластик и проверьте, что сопло чистое перед продолжением"
    lines = wrap(text, 240)
    assert len(lines) > 1
    assert " ".join(lines).split() == text.split()
    assert all(measure(line, SMALL) <= 240 for line in lines)


def test_word_wider_than_field():
    name = "very_long_object_name_from_slicer_id_0_copy_0"
    lines = wrap(f"» {name}", 264)
    assert lines[0].endswith("_")
    assert "".join(lines) == f"» {name}"
    assert all(measure(line, SMALL) <= 264 for line in lines)


def test_word_without_separators_is_cut_by_letters():
    lines = wrap("W" * 60, 100)
    assert "".join(lines) == "W" * 60
    assert all(measure(line, SMALL) <= 100 for line in lines)


def test_explicit_breaks_stay():
    assert wrap(" park\\r X117 Y220", 264) == [" park", " X117 Y220"]
    assert wrap("one\n\ntwo", 264) == ["one", "", "two"]


def test_too_many_lines():
    shown = fit("word " * 100, Field(100, 3, 400))
    lines = shown.split("\\r")
    assert len(lines) == 3
    assert shown.endswith("..")
    assert measure(lines[-1], SMALL) <= 100


def test_too_many_bytes():
    shown = fit("слово " * 30, Field(240, 20, 60))  # кириллица — два байта
    assert shown.endswith("..")
    assert len(shown.encode()) <= 60


def test_backslash_does_not_reach_screen():
    assert fit("C:\\temp\\", FIELDS["dialog.ttext"]) == "C:/temp/"


def test_unknown_character_is_widest():
    assert measure("漢", SMALL) == max(SMALL.values())


# Сверка с прошивкой


def wrapping_components() -> dict[str, dict[str, int]]:
    """`страница.компонент` с isbr = 1 -> числовые атрибуты."""
    found = {}
    block = re.compile(r"^component (\w+)[^\n]*\n(.*?)^\}", re.DOTALL | re.MULTILINE)
    for path in (FIRMWARE / "pages").glob("*.txt"):
        for name, body in block.findall(path.read_text()):
            attrs = {
                key: int(value)
                for key, value in re.findall(r"^    (\w+) += (\d+)", body, re.MULTILINE)
            }
            if attrs.get("isbr") == 1:
                found[f"{path.stem}.{name}"] = attrs
    return found


@needs_firmware
def test_fields_match_firmware():
    components = wrapping_components()
    assert (
        set(FIELDS)
        == {
            name
            for name in components
            if name.split(".")[0] in {f.split(".")[0] for f in FIELDS}
        }
        - FIXED
    )
    for name, field in FIELDS.items():
        attrs = components[name]
        if attrs["type"] == 62:  # SLText: прокрутка, справа запас под палец
            assert field.width <= attrs["w"]
            assert field.size <= attrs["txt_maxl"]
            continue
        size = {3: 16, 4: 24}[attrs["font"]]
        assert field.width == attrs["w"], name
        assert field.size == attrs["txt_maxl"], name
        assert field.font is {16: SMALL, 24: LARGE}[size], name
        line = size + attrs["spay"]
        assert field.lines * line - attrs["spay"] <= attrs["h"], name


@needs_firmware
@pytest.mark.parametrize(
    ("name", "widths"), [("3_Roboto_16.zi", SMALL), ("4_Roboto_24.zi", LARGE)]
)
def test_widths_match_fonts(name, widths):
    """Запись глифа в .zi — 10 байт: код (2, LE), ширина, …; первая с байта 53."""
    data = (FIRMWARE / "fonts" / name).read_bytes()
    found = {}
    previous = -1
    for offset in range(53, len(data), 10):
        code = int.from_bytes(data[offset : offset + 2], "little")
        if code == 0:  # пустая запись: символа в шрифте нет
            continue
        if code <= previous:
            break
        found[chr(code)] = data[offset + 2]
        previous = code
    assert {c: found[c] for c in widths} == widths
