"""A/B runtime frame-rate probe on this board. No frame or event leaves the worker."""

from pathlib import Path
import sys, time, os, subprocess, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_buddy import maintenance, STATE, UI, read
from device import DEVICE_OPEN, pressed, state, lamp, counts
from live import resources
from pet_local import environment


def probe():
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine

    model = Engine()
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
    try:
        for rate in (30, 12, 30):
            code = None
            try:
                code = int(cam.set_fps(rate))
            except (AttributeError, RuntimeError, ValueError, TypeError):
                code = 'error'
            t = time.monotonic()
            cpu = time.process_time()
            n = 0
            while time.monotonic() - t < 6:
                if select.select([sys.stdin], [], [], 0)[0]:
                    return
                img = cam.read(block_ms=250)
                if img is None:
                    continue
                model.step(img)
                del img
                n += 1
                if select.select([sys.stdin], [], [], 0.48)[0]:
                    return
            used = round(100 * (time.process_time() - cpu) / (time.monotonic() - t), 2)
            data = Path("/proc/ax_proc/vin/statistics").read_text()
            real = float(data.split("[ITP]")[1].strip().splitlines()[1].split()[5])
            print(
                "probe",
                rate,
                "rc",
                code,
                "actual",
                real,
                "worker CPU",
                used,
                "samples",
                n,
                flush=True,
            )
    finally:
        cam.close()
        model.close()


def run():
    with maintenance() as pref, DEVICE_OPEN() as touch, resources():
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
                    and time.monotonic() - t < 27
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
        assert p.returncode == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"] and sys.stdin.isatty() == False:
        probe()
    elif __debug__ and sys.argv[1:] == ["--idle-camera"]:
        run()
    else:
        raise SystemExit("use --idle-camera")
