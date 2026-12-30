from neptune3_screen.__main__ import parse_args


def test_defaults():
    args = parse_args([])
    assert args.socket == "~/printer_data/comms/klippy.sock"
    assert args.bridge == "screen"
