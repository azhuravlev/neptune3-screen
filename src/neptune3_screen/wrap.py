"""Перенос по словам: поля экрана с isbr=1 сами рвут строку посреди слова.

Ширины символов выписаны из шрифтов прошивки (firmware/src/fonts), размеры полей —
из её страниц; обе таблицы сверяет tests/test_wrap.py.
"""

import re
from typing import NamedTuple

BREAK = "\\r"  # перенос строки в команде экрана; на экране занимает два байта

# первый символ диапазона -> ширины в пикселях, по цифре base36 на символ
ROBOTO_16 = {
    0x20: "757aacb5779a56579999a99999559999ebaab99bb5aa9dbb9babbbbeaba6868869a9a97a"
    "95695d9aaa79799c989757b",
    0xA0: "55aab95b7d8896d8797769855788bcb8bbbbbbfb99996677cbbbbbb9bbbbbbaa999999d9"
    "99996677a9aaaaaaa99998a8",
    0x400: "99d9bb57ahgdabbbbaa9c9fabbacdbbb9abbcabbdfcdabda99a8a9d9999ab9a9a998b999"
    "dcac99d999a899576dca9999",
    0x2013: "bc",
    0x2026: "b",
    0x2116: "f",
}
ROBOTO_24 = {
    0x20: "b78geif699ce797beeeeeeeeee66dedclgffgeegh8egeligggffgfglfgf8b8bd8dddedad"
    "d67d8kdede9dadciccda8ag",
    0xA0: "76efgf8fbibce9ibadaa9ed889bciijcgggghgmgeeee99a9gigggggdgffffgfeddddddkd"
    "dddd99a9edeeeeeeeddddced",
}


def char_widths(ranges: dict[int, str]) -> dict[str, int]:
    return {
        chr(first + i): int(digit, 36)
        for first, digits in ranges.items()
        for i, digit in enumerate(digits)
    }


SMALL, LARGE = char_widths(ROBOTO_16), char_widths(ROBOTO_24)


class Field(NamedTuple):
    width: int
    lines: int
    size: int  # txt_maxl, байт
    font: dict[str, int] = SMALL


FIELDS = {
    "dialog.ttext": Field(240, 13, 400),
    "error.tmsg": Field(256, 6, 300),
    "error.thint": Field(256, 3, 120),
    "screws.tstate": Field(256, 3, 120),
    "screws.thint": Field(224, 5, 120),
    "pid.thint": Field(256, 2, 80),
    "filament.thint": Field(256, 2, 80),
    "wait.t1": Field(256, 4, 128, LARGE),
    "askprint.t0": Field(256, 3, 128),
    "main.tstatus": Field(160, 3, 60),
    "printpause.tstatus": Field(104, 3, 60),
    "kbd_num.ttitle": Field(212, 3, 48),
    "console.slt0": Field(252, 200, 1000),  # прокручивается: высота не предел
    **{f"screws.ts{i}": Field(112, 3, 40) for i in range(1, 5)},
    **{f"journal.e{i}": Field(248, 3, 160) for i in range(1, 7)},
    **{f"objects.b{i}": Field(264, 3, 80) for i in range(1, 7)},
    **{f"positions.b{i}": Field(264, 3, 80) for i in range(1, 7)},
}

# части длинного слова: имя файла или объекта делится после разделителя
PIECES = re.compile(r"[^_\-./]*[_\-./]+|[^_\-./]+")


def measure(text: str, font: dict[str, int]) -> int:
    """Ширина строки в пикселях; символ не из шрифта считается самым широким."""
    widest = max(font.values())
    return sum(font.get(c, widest) for c in text)


def wrap(text: str, width: int, font: dict[str, int] = SMALL) -> list[str]:
    """Строки не шире width; готовые переносы (`\\r` экрана, `\\n`) остаются."""

    def fits(line: str) -> bool:
        return measure(line, font) <= width

    lines: list[str] = []
    for paragraph in re.split(r"\\r|\r?\n|\r", text):
        line = ""
        # оставшийся «\» экран принял бы за начало управляющей последовательности
        for word in re.findall(r"\s*\S+", paragraph.replace("\\", "/")):
            if fits(line + word):
                line += word
                continue
            if line and fits(word.lstrip()):
                lines.append(line)
                line = word.lstrip()
                continue
            for piece in PIECES.findall(word):  # слово шире целой строки
                rest = piece
                if line and not fits(line + rest):
                    lines.append(line)
                    line, rest = "", rest.lstrip()
                while not fits(line + rest):
                    cut = next(n for n in range(len(rest), 0, -1) if fits(rest[:n]))
                    lines.append(rest[:cut])
                    rest = rest[cut:]
                line += rest
        lines.append(line)
    return lines


def fit(text: str, field: Field) -> str:
    """Текст для поля: перенос по словам, лишнее обрезано с `..`."""
    lines = wrap(text, field.width, field.font)
    tail = ".." if len(lines) > field.lines else ""
    lines = lines[: field.lines]
    while True:
        result = BREAK.join(lines) + tail
        shown = measure(lines[-1] + tail, field.font)
        if shown <= field.width and len(result.encode()) <= field.size:
            return result
        tail = ".."
        if lines[-1]:
            lines[-1] = lines[-1][:-1]
        else:
            lines.pop()
