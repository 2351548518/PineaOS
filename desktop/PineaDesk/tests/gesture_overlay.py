"""One hardware trial of the allowed benchmark mode/back pair, never start a benchmark.
Run only on the default, idle desktop with explicit approval for both operations.
The test helper supplies an in-memory opt-in and observes pixel counts, never frames.
"""

from pathlib import Path
import json
import os
import signal
import subprocess
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exclusive_cycle import (
    trusted_benchmark,
    idle,
    wait_home,
    PENDING,
    STATE,
    DEVICE_OPEN,
    only,
    pressed,
    BUSY,
    remaining,
    state,
    PRESETS,
)
import background
import exclusive_pet as pet
import gesture_runner as gestures
from registry import list_apps


def test_cycle():
    assert os.getuid() == 0 and trusted_benchmark()
    assert (STATE / "inflight").exists() and not (STATE / "trial.once").exists()
    _, target, actions = PRESETS["mode"]
    assert target == "benchmark" and actions == [[58, 448], [24, 24]]
    assert not (background.UI / "gesture-control").exists()
    assert (
        not subprocess.run(["systemctl", "is-active", "--quiet", background.GESTURE]).returncode
        == 0
    )
    who = idle()
    index = {row["id"]: row for row in list_apps()}
    assert target in index
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", "from maix import app;app.switch_app('benchmark')"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    ticket = PENDING.read_bytes()
    observed = []
    sent = []
    original = pet.display

    def observe(*args):
        def report(*values):
            found = gestures.holder()
            simultaneous = len(found) == 2 and any(
                pet._gesture_service(Path("/proc") / str(p), target) for p in found
            )
            observed.append((values, simultaneous))
            print("hardware", values, "assistant present", simultaneous, flush=True)

        return original(*args[:3], seconds=0.45, report=report)

    def follow(args, **kwargs):
        assert args[-3:] == ["--go", "--follow", "benchmark"]
        sent.append(args[-1])

    enabled = {"exclusive": True}
    started = time.time()
    try:
        assert pet._ticket() == target and trusted_benchmark()
        with (
            patch.object(pet, "enabled", return_value=enabled),
            patch.object(subprocess, "Popen", side_effect=follow),
        ):
            assert pet.launch_go(index) and sent == [target]
        with DEVICE_OPEN() as fd:
            assert (
                only("pinea_desk") == who
                and not pressed(fd.fileno())
                and not BUSY.exists()
                and not remaining()
            )
            assert state() == str(who[0]) + " home" and pet._ticket() == target
            (STATE / "inflight").unlink()
            os.kill(who[0], signal.SIGINT)
    finally:
        if (
            (STATE / "inflight").exists()
            and only("pinea_desk") == who
            and PENDING.is_file()
            and PENDING.read_bytes() == ticket
        ):
            PENDING.unlink()
    background.start_gesture(target, actions)
    try:
        with (
            patch.object(pet, "enabled", return_value=enabled),
            patch.object(pet, "display", side_effect=observe),
        ):
            pet.run(target, via_go=True)
    finally:
        assert wait_home(who)
    for _ in range(18):
        result = json.loads(gestures.REPORT.read_text())
        if result["status"].startswith("已验证"):
            break
        time.sleep(0.1)
    assert result["ts"] >= int(started) and result["app"] == target
    print("gesture", result["status"], result["done"], flush=True)
    assert result["status"] == "已验证切换模式并回到桌面" and result["done"] == 2
    assert len(observed) == 2
    (draw, _), (restore, overlap) = observed
    assert (
        overlap
        and draw[0] == "draw"
        and draw[1] > 0
        and restore == ("restore", draw[1], "verified", True)
    )
    print("PASS concurrent exclusive display and installed gesture service")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--mode-and-back"]:
        raise SystemExit("Explicit operation required")
    test_cycle()
