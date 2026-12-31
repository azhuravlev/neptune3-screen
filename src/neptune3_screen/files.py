"""Файлы G-кода на хосте: миниатюры `;simage:`."""

from pathlib import Path

PREVIEW_MAX = 100  # записей, как в Marlin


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
