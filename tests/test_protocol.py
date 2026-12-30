from neptune3_screen.protocol import FrameParser, Touch, encode

PAUSE = bytes.fromhex("5aa506 83100a010001")


def test_encode_appends_terminator():
    assert encode("page main") == b"page main\xff\xff\xff"


def test_encode_long_command_intact():
    command = 'printpause.t0.txt="' + "x" * 60 + '"'
    assert encode(command) == command.encode() + b"\xff\xff\xff"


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


def test_frames_seen_on_printer():
    # Кадры, пришедшие с экрана на принтере 2026-12-30
    data = bytes.fromhex("5aa50683220201000f 5aa5068310460100 04")
    assert FrameParser().feed(data) == [Touch(0x2202, 0x0F), Touch(0x1046, 4)]
