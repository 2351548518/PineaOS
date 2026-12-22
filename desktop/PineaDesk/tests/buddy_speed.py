"""Local camera measurements. Only aggregate counters leave the worker."""

from pathlib import Path
import sys, time, os, subprocess, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_buddy import maintenance, STATE, UI, read
from device import DEVICE_OPEN, pressed, state, lamp, counts

go = ROOT.parents[1] / "agent/MiniCPM_Go/app"
if (go / "ambient").is_dir():
    sys.path[:0] = [
        str(go / name) for name in ("ambient", "voice", "companions", "runtime", "runtime/tools")
    ]
else:
    sys.path.insert(0, str(ROOT.parent / "MiniCPM_Go/app"))  # flat board fixture
from live import resources
from pet_local import environment


def probe():
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine, serve
    import math

    def report(label, elapsed, records, used):
        times = sorted((b - a) * 1000 for a, b in zip(records, records[1:]))
        assert len(times) > 10

        def q(p):
            return round(times[math.ceil(len(times) * p) - 1], 1)

        print(
            "probe",
            label,
            "seconds",
            round(elapsed, 2),
            "fps",
            round(len(times) * 1000 / sum(times), 2),
            "ms p50/95/max",
            q(0.5),
            q(0.95),
            q(1),
            "cpu",
            round(100 * used / elapsed, 1),
            flush=True,
        )

    class Link:
        def fileno(self):
            return sys.stdin.fileno()

        def setblocking(self, active):
            pass

        def send(self, data):
            return len(data)

    class Finished(Exception):
        pass

    class Bench(Engine):
        def _hands(self, frame, now):
            samples.append(time.monotonic())
            return super()._hands(frame, now)

        def step(self, frame):
            event = super().step(frame)
            if target:
                self.interval = target
            if time.monotonic() - start > length:
                raise Finished
            return event

    try:
        os.setpriority(os.PRIO_PROCESS, 0, 5)
    except OSError:
        pass
    model = Bench()
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
    try:
        for target, length in ((0.05, 1.2), (0.20, 6), (0.05, 8), (None, 8)):
            samples = []
            start = time.monotonic()
            cpu = time.process_time()
            try:
                serve(Link(), model, cam)
            except Finished:
                if length > 2:
                    report(
                        target or 'policy',
                        time.monotonic() - start,
                        samples,
                        time.process_time() - cpu,
                    )
            else:
                return
    finally:
        cam.close()
        model.close()


def run():
    with maintenance() as pref, DEVICE_OPEN() as touch, resources():
        assert pref.get("mode") in ("local", "cloud")
        home = state()
        before = counts()
        p = subprocess.Popen(
            [sys.executable, "-IBu", str(Path(__file__).resolve()), "--worker"],
            env=environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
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
                    and time.monotonic() - t < 48
                )
                time.sleep(0.05)
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            for line in p.stdout:
                if line.startswith(b"probe "):
                    print(line.decode().strip())
        if p.returncode:
            print(p.stderr.read()[-520:])
        assert p.returncode == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"] and sys.stdin.isatty() == False:
        probe()
    elif __debug__ and sys.argv[1:] == ["--idle-camera"]:
        run()
    else:
        raise SystemExit("use --idle-camera")
