"""Short interactive camera diagnostic. Only aggregate counts leave this process."""

import select, sys, time, os, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_buddy import maintenance, UI, read
from device import DEVICE_OPEN, pressed, state, lamp, counts
from live import resources
from pet_local import environment


def probe():
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine, GESTURES
    from collections import Counter

    stats = Counter()
    model = Engine()
    detector = model.hand._detector

    class Inspect:
        def detect(self, img, **kw):
            raw = detector.detect(img, **kw)
            if raw:
                stats['raw'] += 1
            else:
                relaxed = detector.detect(
                    img, conf_th=0.48, iou_th=0.45, conf_th2=0.55, landmarks_rel=False
                )
                if relaxed:
                    stats['relaxed_only'] += 1
            return raw

    model.hand._detector = Inspect()
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
    try:
        cam.set_fps(12)
        start = time.monotonic()
        print("probe ready", flush=True)
        for span in range(1, 13):
            while time.monotonic() - start < 5 * span:
                if select.select([sys.stdin], [], [], 0)[0]:
                    return
                img = cam.read(block_ms=250)
                if img is None:
                    continue
                v = model.hand.step(img)
                stats["frames"] += 1
                if 'bbox' in v:
                    stats["complete"] += 1
                if v["event"] in GESTURES:
                    stats['classified'] += 1
                if v["score"]:
                    stats['hits'] += 1
                del img, v
            print(
                "probe",
                span * 5,
                *(
                    stats[k]
                    for k in ("frames", "raw", "relaxed_only", "complete", "classified", "hits")
                ),
                flush=True,
            )
    finally:
        cam.set_fps(30)
        cam.close()
        model.close()


def run():
    with maintenance() as pref, DEVICE_OPEN() as touch, resources():
        if pref.get('mode') not in ('local', 'cloud'):
            raise RuntimeError("mode paused")
        home = state()
        before = counts()
        p = subprocess.Popen(
            [sys.executable, "-IBu", str(Path(__file__).resolve()), "--worker"],
            env=environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.PIPE,
        )
        try:
            t = time.monotonic()
            while p.poll() is None:
                assert (
                    not pressed(touch.fileno())
                    and home == state()
                    and lamp() > 0
                    and counts() >= before > 0
                    and read(UI / "buddy.json") == pref
                    and time.monotonic() - t < 70
                )
                if select.select([p.stdout], [], [], 0.05)[0]:
                    line = p.stdout.readline()
                    if line.startswith(b"probe "):
                        print(line.decode().strip(), flush=True)
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        assert p.returncode == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"] and not sys.stdin.isatty():
        probe()
    elif __debug__ and sys.argv[1:] == ["--idle-camera"]:
        run()
    else:
        raise SystemExit("use --idle-camera")
