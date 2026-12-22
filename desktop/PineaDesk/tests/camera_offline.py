"""Explicit short sensor tests on idle board. Discard frames in memory without display."""

import sys, os
from pathlib import Path

base = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(base / "app"), str(base / "tools"), str(base / "tests")]
import camera_surface as cam, settings_surface as shared
from activate import idle
from device import lamp, counts


def exercise(app):
    assert shared.STAGED and os.getuid() == 0 and cam.compatible(app)
    token = idle()
    first = counts()
    pwm = lamp()
    assert pwm > 0 and first > 0
    colours = 0

    def sample(data, n):
        nonlocal colours
        if n < 4 or n % 7 == 0:
            colours = max(colours, len({data[i : i + 3] for i in range(0, len(data), 3 * 59)}))
        assert lamp() == pwm and counts() >= first

    try:
        result = shared.pump("offline", sample, True, 3.4, app=app, launcher=cam.launcher(app))
        print("result", app, result, "palette", colours, flush=True)
        assert result["frames"] >= 1 and colours > 4
        if result["frames"] == 1:
            assert app in ("thermal_camera", "tof_camera")
            print("DISPLAY ONLY, no sensor-stream evidence", app)
    finally:
        assert lamp() == pwm and counts() >= first and idle() == token
        print("desktop OK", app, pwm, flush=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3 or sys.argv[1] != "--preview-only":
        raise SystemExit("Explicit preview required")
    exercise(sys.argv[2])
