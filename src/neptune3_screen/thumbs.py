"""Миниатюры G-кода для буферов `cp` экрана: PNG из заголовка OrcaSlicer -> ColPic.

ColPic — текстовый формат картинок экранов Elegoo:
- двоичная часть: заголовок 32 байта, палитра RGB565 по убыванию частоты,
  затем RLE по индексам палитры;
- текст: каждые 3 байта -> 4 символа по 6 бит, начиная с `0`, причём `\\` заменяется на `~`.

Реализация своя, по описанию формата.
"""

import base64
import struct
import zlib
from collections import Counter
from functools import lru_cache
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
COLPIC_MARK = 0x05DDC33C
COLPIC_HEAD = struct.Struct(
    "<B3xIIIII8x"
)  # версия, ширина, высота, метка, палитра, данные
RUN_MAX = 255
BLACK = 0x0020  # чистый 0x0000 экран рисует не как чёрный, берём ближайший


def png_thumbnails(path: Path) -> list[tuple[int, int, bytes]]:
    """PNG-миниатюры `; thumbnail begin WxH LEN` … `; thumbnail end` из заголовка."""
    found, lines, size = [], None, (0, 0)
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith(";"):
                    break  # начался G-код, миниатюры Orca пишет раньше
                if line.startswith("; thumbnail begin "):
                    w, h = line.split()[3].split("x")
                    lines, size = [], (int(w), int(h))
                elif line == "; thumbnail end" and lines is not None:
                    found.append((*size, base64.b64decode("".join(lines))))
                    lines = None
                elif lines is not None:
                    lines.append(line[1:].strip())
    except (OSError, ValueError):
        return found
    return found


def pick(thumbs: list[tuple[int, int, bytes]], size: int) -> bytes | None:
    """Наименьшая миниатюра не меньше size, иначе наибольшая."""
    if not thumbs:
        return None
    big = [t for t in thumbs if min(t[0], t[1]) >= size]
    if big:
        return min(big, key=lambda t: t[0] * t[1])[2]
    return max(thumbs, key=lambda t: t[0] * t[1])[2]


def decode_png(data: bytes) -> tuple[int, int, int, list[bytearray]]:
    """(ширина, высота, байт на пиксель, строки) для 8-битного RGB/RGBA без interlace."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    pos, idat, head = len(PNG_SIGNATURE), [], None
    while pos + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if head is None:
        raise ValueError("no IHDR")
    w, h, depth, color, _, _, interlace = head
    if depth != 8 or color not in (2, 6) or interlace:
        raise ValueError(f"unsupported PNG: depth {depth}, color {color}")
    bpp = 3 if color == 2 else 4
    stride = w * bpp
    raw = zlib.decompress(b"".join(idat))
    rows, prev = [], bytearray(stride)
    for y in range(h):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        if kind == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 0xFF
        elif kind == 2:
            line = bytearray((a + b) & 0xFF for a, b in zip(line, prev))
        elif kind == 3:
            for x in range(stride):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif kind == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b, c = prev[x], prev[x - bpp] if x >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                line[x] = (line[x] + pred) & 0xFF
        elif kind:
            raise ValueError(f"bad PNG filter {kind}")
        rows.append(line)
        prev = line
    return w, h, bpp, rows


def rgb565(r: int, g: int, b: int) -> int:
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


def scaled_pixels(png: bytes, size: int, background: tuple[int, int, int]) -> list[int]:
    """Квадрат size×size в RGB565, ближайший сосед, прозрачность поверх фона."""
    w, h, bpp, rows = decode_png(png)
    br, bg, bb = background
    out = []
    for ty in range(size):
        row = rows[ty * h // size]
        for tx in range(size):
            i = tx * w // size * bpp
            r, g, b = row[i], row[i + 1], row[i + 2]
            if bpp == 4:
                a = row[i + 3]
                r = (r * a + br * (255 - a)) // 255
                g = (g * a + bg * (255 - a)) // 255
                b = (b * a + bb * (255 - a)) // 255
            out.append(rgb565(r, g, b) or BLACK)
    return out


def colpic(pixels: list[int], w: int, h: int, colors: int = 1024) -> str:
    """Закодировать RGB565 в ColPic, не больше colors цветов (до 1024)."""
    counts = Counter(pixels)
    palette = [c for c, _ in counts.most_common(min(colors, 1024))]
    index = {c: i for i, c in enumerate(palette)}
    for c in counts:
        if c not in index:  # редкий цвет -> ближайший из палитры
            index[c] = min(range(len(palette)), key=lambda i: _distance(palette[i], c))
    data = bytearray()
    last_hi, pos = 0, 0
    while pos < len(pixels):
        run = 1
        while (
            run < RUN_MAX
            and pos + run < len(pixels)
            and pixels[pos + run] == pixels[pos]
        ):
            run += 1
        hi, lo = divmod(index[pixels[pos]], 32)
        if hi != last_hi:
            data.append(0xE0 | hi)
            last_hi = hi
        data += bytes([run << 5 | lo]) if run <= 6 else bytes([lo, run])
        pos += run
    raw = COLPIC_HEAD.pack(3, w, h, COLPIC_MARK, 2 * len(palette), len(data))
    raw += struct.pack(f"<{len(palette)}H", *palette) + data
    raw += bytes(-len(raw) % 3)
    text = bytearray()
    for i in range(0, len(raw), 3):
        n = int.from_bytes(raw[i : i + 3], "big")
        text += bytes((n >> shift & 0x3F) + 48 for shift in (18, 12, 6, 0))
    return text.replace(b"\\", b"~").decode("ascii")


def _distance(a: int, b: int) -> int:
    return (
        abs((a >> 11) - (b >> 11))
        + abs((a >> 5 & 0x3F) - (b >> 5 & 0x3F))
        + abs((a & 0x1F) - (b & 0x1F))
    )


@lru_cache(maxsize=64)
def thumbnail(
    path: Path, mtime_ns: int, size: int, background: tuple[int, int, int], colors: int
) -> str | None:
    """ColPic миниатюры файла или None; mtime_ns в ключе кэша сбрасывает его при изменении файла.

    PNG из `.thumbs` Moonraker берётся целиком, у G-кода — из заголовка.
    """
    if path.suffix.lower() == ".png":
        try:
            png = path.read_bytes()
        except OSError:
            return None
    else:
        png = pick(png_thumbnails(path), size)
    if png is None:
        return None
    try:
        pixels = scaled_pixels(png, size, background)
    except (ValueError, zlib.error):
        return None
    return colpic(pixels, size, size, colors)
