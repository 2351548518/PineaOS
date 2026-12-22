"""Opt-in board test. A temporary synthetic UI, no screenshots or user text sent to MAP.

This is a hardware integration test. Run only with an idle board, --synthetic-map
and the companion PineaDesk tests/ and tools/ trees. Never installed at boot.
"""

from pathlib import Path
import os, sys, subprocess, time, signal
from contextlib import contextmanager
from unittest.mock import patch
import shutil
from PIL import ImageChops, ImageStat

BASE = Path(__file__).resolve().parents[1]
DESK = next(
    d
    for d in (
        BASE.parent / "desk",
        BASE.parent / "PineaDesk",
        BASE.parents[1] / "desktop/PineaDesk",
    )
    if d.is_dir()
)
sys.path[:0] = [str(BASE / "app"), str(BASE / "tests"), str(DESK / "tools"), str(DESK / "tests")]
import gestures, gesture_runner as runner, operator_scope as scope, observe, goal_operator as op
from goal_model_probe import sample, hit

GOAL = "逐页点击 NEXT，直到显示 Page 3 / 3 完成。"
from activate import idle, wait_home
from device import PENDING, DEVICE_OPEN, pressed, BUSY, remaining, state
from install import STATE

TARGET = "pineago_navigation_fixture"
ROOT = scope.ROOT / TARGET
INFO = ROOT.parent / "app.info"
SOURCE = """
import sys,time
from pathlib import Path
from maix import app,display,touchscreen,image
from PIL import Image
folder=Path(__file__).resolve().parent
display0=display.Display(width=640,height=480)
touch=touchscreen.TouchScreen()
scene=1
held=False
accept=0
until=time.monotonic()+95
while not app.need_exit() and time.monotonic()<until and not (folder/"finish").exists():
    if not (folder/("shown"+str(scene))).exists():
        pixels=Image.open(folder/(str(scene)+".png")).convert("RGB").tobytes()
        display0.show(image.from_bytes(640,480,image.Format.FMT_RGB888,pixels,copy=True))
        (folder/("shown"+str(scene))).touch()
    x,y,down=touch.read()
    if down and not held and scene<3 and time.monotonic()>=accept:
        if 173<=y<=304 and ((scene==1 and 355<=x<=602) or (scene==2 and 38<=x<=285)):
            scene+=1
            accept=time.monotonic()+.45
        else:
            (folder/"missed").write_text(str((x==0,y==0,355<=x<=602,173<=y<=304)))
            break
    held=down
    time.sleep(.012)
"""


def replace_info(content):
    tmp = INFO.with_name(".info-go-test")
    with tmp.open("xb") as f:
        f.write(content)
    tmp.chmod(INFO.stat().st_mode & 0o777)
    tmp.replace(INFO)


@contextmanager
def fixture():
    assert os.getuid() == 0 and not ROOT.exists() and not ROOT.is_symlink()
    original = INFO.read_bytes()
    assert TARGET.encode() not in original
    record = ("\n[" + TARGET + "]\nname=Page Test\nversion=0.1\nexec=main.py\n").encode()
    ROOT.mkdir(mode=0o755)
    try:
        (ROOT / "main.py").write_text(SOURCE)
        (ROOT / "app.yaml").write_text("id: " + TARGET + "\nname: Page Test\nversion: 0.1\n")
        for n in [1, 2, 3]:
            sample(n, n == 1, 3).save(ROOT / (str(n) + ".png"))
        assert INFO.read_bytes() == original
        replace_info(original + record)
        yield
    finally:
        (ROOT / "finish").touch()
        current = INFO.read_bytes()
        if current.endswith(record):
            replace_info(current[: -len(record)])
        elif TARGET.encode() in current:
            raise RuntimeError("registry concurrently changed")
        assert ROOT == Path("/maixapp/apps/pineago_navigation_fixture") and ROOT.resolve() == ROOT
        shutil.rmtree(ROOT)


def exercise():
    who = idle()
    assert not PENDING.exists() and not (STATE / "trial.once").exists()

    def switch():
        subprocess.run(
            [sys.executable, "-IB", "-c", "from maix import app;app.switch_app('" + TARGET + "')"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        ticket = PENDING.read_bytes()
        try:
            assert ticket == (str(ROOT / "main.py") + "\n" + TARGET + "\n\n").encode()
            with DEVICE_OPEN() as fd:
                assert (
                    runner.only("pinea_desk") == who
                    and not pressed(fd.fileno())
                    and not BUSY.exists()
                    and not remaining()
                )
                assert state() == str(who[0]) + " home"
                (STATE / "inflight").unlink()
                os.kill(who[0], signal.SIGINT)
        finally:
            if (
                (STATE / "inflight").exists()
                and runner.only("pinea_desk") == who
                and PENDING.is_file()
                and PENDING.read_bytes() == ticket
            ):
                PENDING.unlink()

    if sys.argv[1:] == ["--synthetic-local"]:
        import json

        def fake(image, goal, opts, context, guard):
            guard()
            if (ROOT / "shown3").exists():
                return json.dumps(dict(action="done", scene="navigation", evidence="Page 3 / 3"))
            return json.dumps(
                dict(
                    action="tap",
                    scene="navigation",
                    label="NEXT",
                    tag="A" if context else "B",
                    evidence="menu page",
                    expect="next page",
                )
            )

        observe.infer = fake
    sent = []
    received = []
    frames = []
    real = observe.reader
    real_dispatch = runner.dispatch

    def checked_dispatch(fd, path, *args):
        assert len(sent) < 2 and len(path) == 1
        a, b = path[0]
        assert hit([b, 479 - a], not sent), "unsafe action for the fixture"
        sent.append([b, 479 - a])
        return real_dispatch(fd, path, *args)

    @contextmanager
    def synthetic_reader(t, check):
        # Local hardware capture is compared against the generated fixture only.
        # Return a fresh render to the cloud path; never pass through device pixels.
        with real(t, check) as capture:

            def scene():
                im = capture()
                n = 3 if (ROOT / "shown3").exists() else 2 if (ROOT / "shown2").exists() else 1
                assert (ROOT / ("shown" + str(n))).exists() and not (ROOT / "missed").exists()
                expected = sample(n, n == 1, 3)
                actual = im.point(lambda x: 255 if x > 135 else 0)
                ref = expected.point(lambda x: 255 if x > 135 else 0)
                diff = ImageStat.Stat(ImageChops.difference(actual, ref)).mean[0]
                assert diff < 0.35, ("fixture mismatch", round(diff, 3))
                frames.append(n)
                return expected

            yield scene

    def update(label, n):
        print(label, n, flush=True)
        received.append((label, n))

    with fixture():
        item = scope.pin(TARGET)
        with scope.allowed_scope(item):
            op.validate_goal(TARGET, GOAL)
            switch()
            try:
                with (
                    patch.object(observe, "reader", synthetic_reader),
                    patch.object(runner, "dispatch", checked_dispatch),
                ):
                    runner.run(TARGET, [], update, goal=GOAL, operator=True)
                assert len(sent) == 2 and received[-1][0].startswith("模型复核达成")
                assert set(frames) == {1, 2, 3} and (ROOT / "shown3").is_file()
                print("PASS physical", sent, "local frame checks", frames, flush=True)
            finally:
                print(
                    "fixture pages",
                    sorted(p.name for p in ROOT.glob("shown*")),
                    "missed",
                    (ROOT / "missed").read_text() if (ROOT / "missed").exists() else False,
                    flush=True,
                )
                (ROOT / "finish").touch()
                wait_home(who)
    assert TARGET.encode() not in INFO.read_bytes() and not ROOT.exists()
    print("PASS temporary app removed and desktop restored")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["--synthetic-map"], ["--synthetic-local"]):
        raise SystemExit("explicit synthetic test only")
    exercise()
