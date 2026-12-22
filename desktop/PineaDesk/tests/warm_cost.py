"""Measure optional vision imports without altering installed applications."""

import os, sys, time, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from bridge_check import check
import session
from device import check as idle, state


def compare():
    who = idle("pinea_desk")
    assert state() == str(who[0]) + " home"
    base = ROOT / "app"
    text = (base / "client.py").read_text("utf8")
    with tempfile.TemporaryDirectory() as tmp:
        session.HERE = Path(tmp)
        (session.HERE / "session.py").write_bytes((base / "session.py").read_bytes())
        (session.HERE / "pacing.py").write_bytes((base / "pacing.py").read_bytes())
        # Force only the staged diagnostic worker through its import point.
        # Keep the user's warm/cold setting and every installed file untouched.
        marker = '        # SDK16 preload'
        assert text.count(marker) == 1
        text = text.replace(
            marker, '        try:pass # light\n        except ImportError:pass\n' + marker
        )
        for mode in ("light", "numpy", "full"):
            print(mode, flush=True)
            module = {"light": "pass", "numpy": "import numpy", "full": "import numpy,cv2"}[mode]
            (session.HERE / "client.py").write_text(
                text.replace("try:pass # light", "try:" + module), "utf8"
            )
            for name in ("minicpm_go", "benchmark"):
                assert idle("pinea_desk") == who and state() == str(who[0]) + " home"
                check(name, True)


if __name__ == "__main__":
    compare()
