import base64
import struct
import zlib

import pytest

from neptune3_screen.thumbs import (
    COLPIC_HEAD,
    colpic,
    decode_png,
    pick,
    png_thumbnails,
    rgb565,
    scaled_pixels,
    thumbnail,
)


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def make_png(w, h, pixels, bpp=4, filters=(0,)):
    """PNG из списка кортежей пикселей, фильтр строки y = filters[y % len]."""
    stride, raw, prev = w * bpp, bytearray(), bytes(w * bpp)
    for y in range(h):
        line = bytes(v for px in pixels[y * w : (y + 1) * w] for v in px)
        kind = filters[y % len(filters)]
        out = bytearray()
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b, c = prev[x], prev[x - bpp] if x >= bpp else 0
            pred = (0, a, b, (a + b) >> 1, paeth(a, b, c))[kind]
            out.append((line[x] - pred) & 0xFF)
        raw += bytes([kind]) + out
        prev = line

    def chunk(kind, body):
        crc = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    head = struct.pack(">IIBBBBB", w, h, 8, 6 if bpp == 4 else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(bytes(raw)))
        + chunk(b"IEND", b"")
    )


def decode_colpic(text):
    """Обратное преобразование по описанию формата: (w, h, пиксели RGB565)."""
    raw = bytearray()
    for i in range(0, len(text), 4):
        n = 0
        for ch in text[i : i + 4].replace("~", "\\"):
            n = n << 6 | (ord(ch) - 48)
        raw += n.to_bytes(3, "big")
    version, w, h, mark, list_size, data_size = COLPIC_HEAD.unpack_from(raw)
    assert (version, mark) == (3, 0x05DDC33C)
    start = COLPIC_HEAD.size
    palette = struct.unpack_from(f"<{list_size // 2}H", raw, start)
    data = raw[start + list_size : start + list_size + data_size]
    pixels, hi, i = [], 0, 0
    while i < len(data):
        byte = data[i]
        if byte >> 5 == 7:
            hi = byte & 0x1F
            i += 1
            continue
        run, lo = byte >> 5, byte & 0x1F
        if run == 0:
            run, i = data[i + 1], i + 1
        pixels += [palette[hi * 32 + lo]] * run
        i += 1
    return w, h, pixels


PIXELS = [
    ((x * 37) % 256, (y * 53) % 256, (x * y) % 256, 255)
    for y in range(6)
    for x in range(7)
]


@pytest.mark.parametrize("kind", [0, 1, 2, 3, 4])
def test_png_filters(kind):
    w, h, bpp, rows = decode_png(make_png(7, 6, PIXELS, filters=(kind,)))
    assert (w, h, bpp) == (7, 6, 4)
    assert [
        tuple(rows[y][x * 4 : x * 4 + 4]) for y in range(6) for x in range(7)
    ] == PIXELS


def test_png_rgb_and_mixed_filters():
    rgb = [p[:3] for p in PIXELS]
    _, _, bpp, rows = decode_png(make_png(7, 6, rgb, bpp=3, filters=(4, 3, 2, 1, 0)))
    assert bpp == 3
    assert [
        tuple(rows[y][x * 3 : x * 3 + 3]) for y in range(6) for x in range(7)
    ] == rgb


def test_unsupported_png():
    with pytest.raises(ValueError, match="not a PNG"):
        decode_png(b"GIF89a")


def test_alpha_over_background():
    png = make_png(1, 1, [(255, 255, 255, 0)])
    assert scaled_pixels(png, 1, (40, 44, 52)) == [rgb565(40, 44, 52)]


def test_colpic_round_trip():
    pixels = [rgb565(*p[:3]) for p in PIXELS] + [rgb565(10, 10, 10)] * 300
    text = colpic(pixels, 1, len(pixels))
    assert text.isascii()
    assert "\\" not in text
    assert decode_colpic(text) == (1, len(pixels), pixels)


def test_colpic_long_palette():
    pixels = [i * 61 % 65536 or 1 for i in range(1000)]
    assert decode_colpic(colpic(pixels, 40, 25))[2] == pixels


def test_colpic_reduces_palette():
    near, far = rgb565(200, 0, 0), rgb565(0, 0, 200)
    pixels = [near] * 10 + [far] * 10 + [rgb565(208, 0, 0)]
    assert decode_colpic(colpic(pixels, 21, 1, colors=2))[2] == [near] * 10 + [
        far
    ] * 10 + [near]


def thumb_block(size, rgba=(255, 0, 0, 255)):
    """Строки одной PNG-миниатюры Orca size×size, залитой цветом rgba."""
    b64 = base64.b64encode(make_png(size, size, [rgba] * size * size)).decode()
    return [
        f"; thumbnail begin {size}x{size} {len(b64)}",
        *(f"; {b64[i : i + 78]}" for i in range(0, len(b64), 78)),
        "; thumbnail end",
    ]


def orca_text(sizes):
    """G-код OrcaSlicer с красными PNG-миниатюрами заданных размеров."""
    lines = [
        "; HEADER_BLOCK_START",
        "; HEADER_BLOCK_END",
        "",
        "; THUMBNAIL_BLOCK_START",
    ]
    for size in sizes:
        lines += thumb_block(size)
    lines += [
        "; THUMBNAIL_BLOCK_END",
        "G28",
        "; thumbnail begin 1x1 1",
        "; x",
        "; thumbnail end",
    ]
    return "\n".join(lines) + "\n"


def orca_gcode(tmp_path, sizes):
    path = tmp_path / "cube.gcode"
    path.write_text(orca_text(sizes))
    return path


def test_orca_thumbnails(tmp_path):
    thumbs = png_thumbnails(orca_gcode(tmp_path, [48, 300]))
    assert [(w, h) for w, h, _ in thumbs] == [(48, 48), (300, 300)]
    small, big = thumbs[0][2], thumbs[1][2]
    assert pick(thumbs, 52) == big
    assert pick(thumbs, 32) == small
    assert pick(thumbs[:1], 160) == small
    assert pick([], 52) is None


def test_thumbnail_of_file(tmp_path):
    path = orca_gcode(tmp_path, [48])
    text = thumbnail(path, 0, 20, (0, 0, 0), 64)
    assert decode_colpic(text) == (20, 20, [rgb565(255, 0, 0)] * 400)
    plain = tmp_path / "plain.gcode"
    plain.write_text("G28\n")
    assert thumbnail(plain, 0, 20, (0, 0, 0), 64) is None
