"""Linux/ARM transaction edge cases. No hardware access or live data."""

import sys, time, tempfile, json
from pathlib import Path
from unittest.mock import patch

desk = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(desk / "qa45/PineaSDK/app"), str(desk / "qa45/mgo/app")]
from sdk_native import Runner
import sdk_flow as sf
from run_receipt import summary
from sequence import parse_sequence, validate_sequence

p = ["camera", "snap", "photos", "view"]
l = ["settings", "brightness:70", "home", "pet"]
token = "1122334455667788"
for raw in (
    ["snap", "photos"],
    ["camera", "snap", "camera", "snap"],
    ["settings", "brightness:07"],
    ["camera", "photos", "view"],
    ["camera", "snap", "photos"],
    ["camera", "pet"],
    p + l + ["home"],
):
    for fn in (lambda s: Runner(s, 0), validate_sequence):
        try:
            fn(raw)
        except ValueError:
            continue
        raise AssertionError(raw)
for n in range(10, 101):
    r = Runner(["settings", "brightness:" + str(n)], 0)
    assert (
        r.ack("settings", 3) == 1
        and r.begin(8) == 1
        and r.ack("brightness:" + str(n), 9) == 2
        and r.status(99999) == 1
    )
r = Runner(p, 100)
assert r.begin(100) == 0 and r.begin(101) == -4 and r.ack("camera", 102) < 0
r = Runner(l, 0)
assert r.ack("settings", 35001) == -2
r = Runner(l, 0)
assert r.ack("home", 4) == -3
with tempfile.TemporaryDirectory() as d, patch.object(sf, "RESULT", Path(d) / "status"):
    f = sf.Flow(p + l, token)
    plan = dict(steps=p + l, tag=token, start=f.start)
    assert f.camera(b'Q') == f.camera(b'Q') == b'S'
    receipt = dict(path="2026-12-20/000001_222333.jpg", stamp=[1, 2, 3, 4, 5])
    assert (
        f.camera(b'F' + json.dumps(receipt).encode()) == b'K'
        and f.pos == 2
        and f.camera(b'Q') == b'N'
    )
    f.shown("photos")
    f.shown("settings")
    f.begin()
    f.ack("brightness:70")
    f.ack("home")
    f.begin()
    f.ack("pet")
    ev = json.loads(sf.RESULT.read_bytes())
    assert ev["status"] == "done" and summary(plan, ev).startswith("已验证 8 步")
    assert "未收到" in summary(dict(plan, tag="x"), ev)
    assert "未确认" in summary(plan, dict(ev, done=ev["done"][:1]))
    f = sf.Flow(p, token)
    assert f.camera(b'Q') == f.camera(b'Q') == b'S'
    assert f.camera(b'F{}') == f.camera(b'Q') == b'N' and f.status == "stop:receipt"
    f = sf.Flow(p, token)
    assert f.camera(b'Q') == b'S'
    f.cancel("touch")
    assert f.camera(b'Q') == b'N'
    f = sf.Flow(["camera", "home"], token)
    assert f.camera(b'Q') == f.camera(b'Q') == b'P'
    assert f.camera(b'Fnull') == b'K' and f.current() == "home"
print(
    "PASS Rust plan ABI, 91 brightness levels, invalid order, duplicate begin, timeout, interrupted capture, exact view and 8-step receipts"
)
