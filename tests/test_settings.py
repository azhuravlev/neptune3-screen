"""Настройки и About (screen-controls, группа 9)."""

import json

from harness import Harness
from neptune3_screen import settings
from neptune3_screen.core import service_version

PAGE = 0x4203
SHARED = 0x5008
SENSOR = {
    "filament_switch_sensor filament_sensor": {
        "enabled": True,
        "filament_detected": True,
    }
}


def test_reset_presets(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"presets": [[250, 70]] * 5}))
    h = Harness(tmp_path).boot()
    h.press((PAGE, 11), (SHARED, 4))
    assert h.screen.presets[0] == [250, 70]  # без подтверждения не сбрасывается
    h.press((PAGE, 12), (0x5004, 1))
    assert h.screen.presets[0] == [200, 60]
    assert json.loads((tmp_path / "state.json").read_text())["presets"][0] == [200, 60]
    assert h.sent[-1] == "page 11"


def test_filament_sensor_toggle():
    h = Harness().boot(**SENSOR)
    h.press((PAGE, 11))
    assert 'set.tsensor.txt="On"' in h.sent
    h.press((SHARED, 3))
    assert h.gcodes == ["SET_FILAMENT_SENSOR SENSOR=filament_sensor ENABLE=0"]
    assert h.sent[-1] == 'set.tsensor.txt="Off"'


def test_settings_navigation():
    h = Harness().boot()
    h.press((PAGE, 11), (SHARED, 1), (PAGE, 11), (SHARED, 2), (PAGE, 11), (SHARED, 6))
    assert [c for c in h.sent if c.startswith("page ")] == [
        "page macro",
        "page tempset",
        "page about",
    ]


def test_qr(monkeypatch):
    monkeypatch.setattr(settings, "host_address", lambda: "192.168.8.191")
    h = Harness().boot()  # Moonraker нет
    h.screen.klipper_version = "v0.12.0-300"
    h.press((PAGE, 70))
    assert f'about.tsvc.txt="Service {service_version()}"' in h.sent
    assert 'about.tklip.txt="Klipper v0.12.0-300"' in h.sent
    assert 'about.tfw.txt="Screen n3s-4"' in h.sent
    assert 'about.tip.txt="192.168.8.191"' in h.sent
    assert 'about.qr.txt="http://192.168.8.191/"' in h.sent
    h.press((SHARED, 0))
    assert h.sent[-1] == "page set"


def test_host_address_is_ipv4():
    ip = settings.host_address()
    assert ip is None or (ip.count(".") == 3 and not ip.startswith("127."))
