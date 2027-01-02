"""Метаданные G-кода из комментариев слайсера: время, вес, слои.

Ключи как у Moonraker (`estimated_time`, `filament_weight_total`, `layer_count`,
`layer_height`, `first_layer_height`), чтобы страницы не знали источника.
PrusaSlicer и Orca пишут параметры в конец файла, Cura — в начало.
"""

import re
from pathlib import Path
from typing import BinaryIO

CHUNK = 64 * 1024  # байт с начала и с конца файла

# ключ комментария (в нижнем регистре) -> поле метаданных; при нескольких
# ключах одного поля берётся стоящий в словаре раньше («total» до поэкструдерного)
FIELDS = {
    "estimated printing time (normal mode)": "estimated_time",  # Prusa, Orca
    "time": "estimated_time",  # Cura: ;TIME:2548
    "total filament used [g]": "filament_weight_total",  # Prusa
    "total filament weight [g]": "filament_weight_total",  # Orca
    "filament used [g]": "filament_weight_total",  # Prusa, один экструдер
    "total layer number": "layer_count",  # Orca
    "total layers count": "layer_count",  # Orca
    "layer_count": "layer_count",  # Cura
    "layer_height": "layer_height",  # Prusa, Orca
    "layer height": "layer_height",  # Cura
    "first_layer_height": "first_layer_height",  # Prusa
    "initial_layer_print_height": "first_layer_height",  # Orca
}
LINE = re.compile(r";\s*([A-Za-z_ ()\[\]]+?)\s*[:=]\s*(.+)")
DURATION = re.compile(r"(\d+)\s*([dhms])")
UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> float | None:
    """`1d 2h 3m 4s`, `42m 28s` или секунды `2548`."""
    text = text.strip()
    if text.isdigit():
        return float(text)
    parts = DURATION.findall(text)
    if not parts:
        return None
    return float(sum(int(n) * UNITS[unit] for n, unit in parts))


def parse_value(field: str, text: str) -> float | None:
    if field == "estimated_time":
        return parse_duration(text)
    try:
        # у нескольких экструдеров Prusa пишет «12.30, 0.00»
        value = float(text.split(",", maxsplit=1)[0])
    except ValueError:
        return None
    return int(value) if field == "layer_count" else value


def is_command(line: bytes) -> bool:
    line = line.strip()
    return bool(line) and not line.startswith(b";")


def command_bounds(f: BinaryIO) -> dict[str, int]:
    """Начало первой и конец последней команды; нет команд — пусто.

    Не ограничено CHUNK: миниатюры и блок настроек слайсера бывают больше.
    """
    f.seek(0)
    start = 0
    for line in f:
        if is_command(line):
            break
        start += len(line)
    else:
        return {}
    size = f.seek(0, 2)
    window = CHUNK
    while True:
        begin = max(size - window, start)
        f.seek(begin)
        lines = f.read().splitlines(keepends=True)
        if begin > start:
            begin += len(lines.pop(0))  # строка прочитана с середины
        end = position = begin
        for line in lines:
            position += len(line)
            if is_command(line):
                end = position
        if end > begin:
            return {"gcode_start": start, "gcode_end": end}
        window *= 2


def read_metadata(path: Path) -> dict:
    """Поля из начала и конца файла; чего нет или не читается — отсутствует."""
    try:
        with path.open("rb") as f:
            head = f.read(CHUNK)
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(size - CHUNK, len(head)))
            tail = f.read()
            bounds = command_bounds(f)
    except OSError:
        return {}
    found: dict[str, str] = {}  # первое вхождение каждого ключа
    for raw in (head + b"\n" + tail).decode("utf-8", "replace").splitlines():
        if match := LINE.match(raw):
            found.setdefault(match.group(1).lower(), match.group(2))
    meta: dict = {**bounds}
    for key, field in FIELDS.items():  # порядок FIELDS — приоритет ключей поля
        if field not in meta and key in found:
            value = parse_value(field, found[key])
            if value is not None:
                meta[field] = value
    return meta
