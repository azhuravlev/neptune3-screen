"""Файлы G-кода на хосте: список для экрана и миниатюры `;simage:`."""

import os
from pathlib import Path

FILE_COUNT = 25  # 5 страниц по 5 файлов
GCODE_SUFFIXES = (".gcode", ".gco")
PREVIEW_MAX = 100  # записей, как в Marlin


def list_gcodes(directory: Path) -> list[str]:
    """Имена файлов G-кода в корне каталога, новые первыми, не больше 25."""
    try:
        entries = [
            e
            for e in os.scandir(directory)
            if e.is_file() and e.name.lower().endswith(GCODE_SUFFIXES)
        ]
    except OSError:
        return []
    entries.sort(key=lambda e: e.stat().st_mtime, reverse=True)
    return [e.name for e in entries[:FILE_COUNT]]


def read_preview(path: Path) -> list[str]:
    """Записи миниатюры из строк `;simage:`/`;;simage:` в начале файла."""
    records = []
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                last = line.startswith(";;simage:")
                if not last and not line.startswith(";simage:"):
                    break
                records.append(line[9 if last else 8 :].rstrip("\r\n"))
                if last or len(records) >= PREVIEW_MAX:
                    break
    except OSError:
        pass
    return records
