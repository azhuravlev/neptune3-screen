from neptune3_screen.protocol import Console, FrameParser, Touch, encode

PAUSE = bytes.fromhex("5aa506 83100a010001")


def test_encode_appends_terminator():
    assert encode("page main") == b"page main\xff\xff\xff"


def test_encode_long_command_intact():
    command = 'printpause.t0.txt="' + "x" * 60 + '"'
    assert encode(command) == command.encode() + b"\xff\xff\xff"


def test_encode_utf8():
    assert (
        encode('main.tnoz.txt="215°"') == 'main.tnoz.txt="215°"'.encode() + b"\xff" * 3
    )
    assert (
        encode('t.txt="Ёлка"')
        == b't.txt="\xd0\x81\xd0\xbb\xd0\xba\xd0\xb0"\xff\xff\xff'
    )


def test_touch_in_one_chunk():
    assert FrameParser().feed(PAUSE) == [Touch(0x100A, 1)]


def test_frame_split_between_chunks():
    parser = FrameParser()
    assert parser.feed(PAUSE[:4]) == []
    assert parser.feed(PAUSE[4:]) == [Touch(0x100A, 1)]


def test_header_split_between_chunks():
    parser = FrameParser()
    assert parser.feed(b"\x00\x5a") == []
    assert parser.feed(PAUSE[1:]) == [Touch(0x100A, 1)]


def test_write_ack_is_not_a_touch():
    assert FrameParser().feed(bytes.fromhex("5aa503824f4b")) == []


def test_garbage_and_bad_length_dropped():
    data = b"\x01\x02\x5a\x00" + bytes.fromhex("5aa5 1b") + PAUSE
    assert FrameParser().feed(data) == [Touch(0x100A, 1)]


def console_frame(text: str) -> bytes:
    data = bytes([0x42, 0x42, 0x01, len(text)]) + text.encode()
    return bytes([0x5A, 0xA5, len(data)]) + data


def test_long_console_line():
    text = "BED_MESH_CALIBRATE PROFILE=default"
    frame = console_frame(text)
    assert len(frame) > 26
    parser = FrameParser()
    assert parser.feed(frame[:10]) == []
    assert parser.feed(frame[10:] + PAUSE) == [
        Console(0x4201, text),
        Touch(0x100A, 1),
    ]


def test_long_touch_frame_dropped():
    # Длина 27 допустима только консоли: нажатие с ней — мусор
    data = bytes.fromhex("5aa5 1b 83") + PAUSE
    assert FrameParser().feed(data) == [Touch(0x100A, 1)]


def test_frames_seen_on_printer():
    # Кадры, пришедшие с экрана на принтере 2026-12-30
    data = bytes.fromhex("5aa50683220201000f 5aa5068310460100 04")
    assert FrameParser().feed(data) == [Touch(0x2202, 0x0F), Touch(0x1046, 4)]
