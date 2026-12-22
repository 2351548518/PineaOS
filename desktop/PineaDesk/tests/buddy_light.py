"""Local camera measurements. Only aggregate counters leave the worker."""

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

    def measure(img):
        data = img.resize(40, 30).to_bytes()
        mean = sum(data) / len(data)
        sd = (sum((v - mean) ** 2 for v in data) / len(data)) ** 0.5
        stats = Path("/proc/ax_proc/isp/status").read_text().splitlines()

        def field(name, a):
            k = next((j + 1 for j, s in enumerate(stats) if s.startswith(name)), None)
            return (
                stats[k].split()[a] if k and k < len(stats) and len(stats[k].split()) > a else '-'
            )

        print(
            "probe",
            rate,
            i,
            round(mean),
            round(sd),
            field('nIntTime', 0),
            field('nAgain', 0),
            field('nHcgLcgMode', 5),
            field('nHcgLcgMode', 6),
            flush=True,
        )

    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
    try:
        for rate in (0, 12, 20, 30):
            if rate:
                cam.set_fps(rate)
            t = time.monotonic()
            i = 0
            while time.monotonic() - t < 4.2:
                if select.select([sys.stdin], [], [], 0)[0]:
                    return
                img = cam.read(block_ms=250)
                if img is None:
                    continue
                if i <= time.monotonic() - t:
                    measure(img)
                    i += 1
                del img
    finally:
        cam.close()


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
            print(p.returncode, p.stderr.read()[-520:])
        assert p.returncode == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"] and sys.stdin.isatty() == False:
        probe()
    elif __debug__ and sys.argv[1:] == ["--idle-camera"]:
        run()
    else:
        raise SystemExit("use --idle-camera")
