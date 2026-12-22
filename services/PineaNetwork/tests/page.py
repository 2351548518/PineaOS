"""Exercise the installed settings UI with private framebuffer, no display or peripheral input."""

import sys, time, os
from pathlib import Path
from PIL import Image

sys.path.insert(0, "/opt/pineacam/apps16/sdk")
import pinea_runtime as ui

status = Path("/run/pinea-network/status")


def session():
    with ui.Application("settings") as a:
        a._hardware = True
        a.frame()
        for x, y in ((166, 122), (512, 410)):
            before = status.stat().st_mtime_ns
            start = time.monotonic()
            a.event(1, x, y)
            a.poll()
            raw = a.frame()
            # Saving an optional copy only for a local, explicit settings preview.
            if "--save" in sys.argv:
                Image.frombytes("RGB", (640, 480), raw).save("qa/page-start.png")
            while time.monotonic() - start < 14:
                time.sleep(0.08)
                a.event()
                a.poll()
                if a.dirty:
                    raw = a.frame()
                current = dict(line.split("=", 1) for line in status.read_text().splitlines())
                if status.stat().st_mtime_ns > before and current["state"] == "online":
                    time.sleep(0.6)
                    a.event()
                    a.poll()
                    raw = a.frame()
                    print(
                        "page" if x == 166 else "refresh",
                        current["state"],
                        current["total_ms"],
                        "ms",
                    )
                    break
            else:
                raise RuntimeError("no fresh successful MAP probe")
            assert a.adapter is None and not a.errors
            if "--save" in sys.argv:
                Image.frombytes("RGB", (640, 480), raw).save("qa/page.png")
        a.event(4)
        a.frame()
        assert a.result is None


if __name__ == "__main__":
    session()
