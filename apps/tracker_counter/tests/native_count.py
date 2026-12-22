"""Inject synthetic boxes before the real ByteTracker and the Rust page, without opening a camera."""

from pathlib import Path
from types import SimpleNamespace
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "candidate/sdk"))
from pinea_runtime import Application, _driver, _label
from maix import tracker


def trial(start, step, expected):
    obj = _driver("tracker_counter", None)
    obj._tracks = tracker.ByteTracker(120, 0.4, 0.6, 0.8, 10)
    obj._object = tracker.Object
    detect = SimpleNamespace(x=170, y=start, w=104, h=135, class_id=0, score=0.95)
    obj._detector = SimpleNamespace(detect=lambda *a, **k: [detect])
    readings = []

    def text(s, w, h):
        if s.startswith("向下通过"):
            readings.append(int(s.split()[-1]))
        return _label(s, w, h)

    with Application("tracker_counter", adapter=obj) as screen:
        original = screen.mask
        screen.mask = text
        for i in range(24):
            detect.y = start + step * i
            rows = list(obj._objects(None))
            screen.event(5, data=("frame\n640 480 25\n" + "\n".join(rows)).encode())
        screen.frame()
        screen.mask = original
        assert len(rows) > 1 and readings == [expected], (len(rows), readings)


if __name__ == "__main__":
    trial(139, 6, 1)
    trial(288, -6, 0)
    print("ByteTrack + Rust synthetic crossing directions OK")
