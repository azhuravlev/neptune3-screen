"""Протокол стоковой прошивки экрана: команды Nextion-вида и кадры 5A A5."""

from typing import NamedTuple

END = b"\xff\xff\xff"
HEADER = b"\x5a\xa5"
MIN_LEN, MAX_LEN = 3, 26
VAR_READ = 0x83


class Touch(NamedTuple):
    addr: int
    value: int


def encode(command: str) -> bytes:
    return command.encode("ascii", "replace") + END


class FrameParser:
    """Инкрементальный разбор `5A A5 <len> <data>`; отдаёт только нажатия."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[Touch]:
        self.buf += data
        touches = []
        while True:
            start = self.buf.find(HEADER)
            if start < 0:
                # Хвостовой 5A может оказаться началом следующего заголовка
                del self.buf[: len(self.buf) - self.buf.endswith(HEADER[:1])]
                return touches
            del self.buf[:start]
            if len(self.buf) < 3:
                return touches
            length = self.buf[2]
            if not MIN_LEN <= length <= MAX_LEN:
                del self.buf[:1]
                continue
            if len(self.buf) < 3 + length:
                return touches
            frame = self.buf[3 : 3 + length]
            del self.buf[: 3 + length]
            if frame[0] == VAR_READ and length >= 6:
                touches.append(
                    Touch(
                        int.from_bytes(frame[1:3], "big"),
                        int.from_bytes(frame[4:6], "big"),
                    )
                )
