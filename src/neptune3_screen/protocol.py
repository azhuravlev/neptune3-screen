"""Протокол экрана: команды Nextion-вида и кадры 5A A5."""

from typing import NamedTuple

END = b"\xff\xff\xff"
HEADER = b"\x5a\xa5"
VAR_READ = 0x83
CONSOLE = 0x42
# Допустимая длина данных кадра: консоль (KlipperLCD) шлёт строки до 255 байт,
# остальным хватает 26, чтобы мусорный 5A A5 не съедал следующие нажатия
LENGTHS = {CONSOLE: (4, 255)}
DEFAULT_LENGTH = (3, 26)


class Touch(NamedTuple):
    addr: int
    value: int


class Console(NamedTuple):
    addr: int
    text: str


def encode(command: str) -> bytes:
    """Проект n3s-3 и его шрифты в UTF-8: `°`, `»` и кириллица доходят как есть."""
    return command.encode("utf-8") + END


class FrameParser:
    """Инкрементальный разбор `5A A5 <len> <data>`; отдаёт нажатия и текст консоли."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[Touch | Console]:
        self.buf += data
        events: list[Touch | Console] = []
        while True:
            start = self.buf.find(HEADER)
            if start < 0:
                # Хвостовой 5A может оказаться началом следующего заголовка
                del self.buf[: len(self.buf) - self.buf.endswith(HEADER[:1])]
                return events
            del self.buf[:start]
            if len(self.buf) < 4:
                return events
            length, cmd = self.buf[2], self.buf[3]
            lo, hi = LENGTHS.get(cmd, DEFAULT_LENGTH)
            if not lo <= length <= hi:
                del self.buf[:1]
                continue
            if len(self.buf) < 3 + length:
                return events
            frame = self.buf[3 : 3 + length]
            del self.buf[: 3 + length]
            addr = int.from_bytes(frame[1:3], "big")
            if cmd == VAR_READ and length >= 6:
                events.append(Touch(addr, int.from_bytes(frame[4:6], "big")))
            elif cmd == CONSOLE:
                # Байт 3 — длина текста; KlipperLCD её не проверяет, берём остаток
                events.append(Console(addr, frame[4:].decode("utf-8", "replace")))
