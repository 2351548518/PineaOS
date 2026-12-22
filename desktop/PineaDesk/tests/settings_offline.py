"""Opt-in test of a virtual surface. Does not read physical input or present frames."""

import os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import settings_surface as surface


def test(mode, app="settings"):
    assert os.getuid() == 0 and surface.STAGED and surface.compatible(app)
    before = (surface.PWM / "pwmchip0/pwm3/duty_cycle").read_text()
    seen = []

    def inspect(data, n):
        if mode == "smoke":
            red = (255, 1, 0)
            colors = [(1, 2, 3), (3, 2, 1)] * 2 + [red, red, (0, 0, 255), (127, 0, 128), red]
            color = bytes(colors[n])
            assert data == color * (640 * 480)
        # Check only the number of distinct sampled colours. Never serialize pixels.
        seen.append(len({data[i : i + 3] for i in range(0, len(data), 3 * 47)}))

    result = surface.pump(mode, inspect, False, 2.5, app=app)
    assert before == (surface.PWM / "pwmchip0/pwm3/duty_cycle").read_text()
    if mode == "smoke":
        assert len(seen) == 9
    else:
        assert max(seen) >= (4 if app == "photos" else 9)
    result["max_palette"] = max(seen)
    print(
        "FRAMES ONLY (forced stop)" if result.get("forced_stop") else "PASS",
        mode,
        app,
        result,
        flush=True,
    )


if __name__ == "__main__":
    if not __debug__ or not (
        sys.argv[1:] == ["--smoke"] or (len(sys.argv) in (2, 3) and sys.argv[1] == "--offline")
    ):
        raise SystemExit("test mode required")
    test(sys.argv[1][2:], *sys.argv[2:])
