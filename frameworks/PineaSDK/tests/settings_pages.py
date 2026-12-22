"""Exercise all Rust tiles on-device. Only the read API is available to this test."""

from pathlib import Path
import sys

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "candidate/sdk"), str(BASE.parent / "desk/app")]
from pinea_runtime import Application, _driver


class Light:
    def get_backlight(self):
        return 75.0

    def set_backlight(self, *args):
        raise AssertionError("No writes allowed")


class Read:
    def __init__(self):
        self.data = _driver("settings", None)

    def request(self, key, value):
        if key != "settings":
            raise RuntimeError("Unexpected write request")
        return self.data.request(key, value)


def test():
    count = 0
    for i in range(16):
        with Application("settings", Light(), Read()) as page:
            page.frame()
            if i >= 8:
                page.event(3, 450, 221, -270, 0)
                page.frame()
            page.event(1, 166 + 308 * (i % 2), 122 + 85 * ((i % 8) // 2))
            if i == 6:
                assert page.result == "settings"
            else:
                assert not page.result
                page.poll()
                assert len(page.frame()) == 921600
                page.event(4)
                assert not page.result
                page.event(4)
                assert page.result == "home"
            assert not page.errors and page.labels > 0
            count += 1
    print("Settings tiles, no writes", count)


if __name__ == "__main__":
    test()
