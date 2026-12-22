"""One-shot camera worker benchmark, statistics only. Run on the paired ARM64 host.
Stage as projects/MiniCPM_Go/tests/ambient_camera_benchmark.py beside the staged desk directory.
The installed worker stays unchanged. No audio, images, events or labels are exported.
"""

from pathlib import Path
import math, os, sys, time, subprocess

HERE = Path(__file__).resolve()
DESK = HERE.parents[3] / "desk"
LIVE = Path("/maixapp/apps/minicpm_go")
CASES = (
    "base",
    "arena",
    "timing",
    "compact",
    "candidate",
    "candidate_arena",
    "candidate_pages",
    "candidate_720",
    "candidate_trim",
    "quality_1440",
    "quality_720",
)


def mem():
    raw = Path("/proc/self/smaps_rollup").read_text().splitlines()
    return tuple(
        round(int(next((s for s in raw if s.startswith(k)), k + " 0").split()[1]) / 1024, 2)
        for k in ("Pss:", "AnonHugePages:", "Private_Dirty:")
    )


def cmm():
    return int(
        Path("/proc/ax_proc/mem_cmm_info")
        .read_text()
        .splitlines()[-1]
        .split("used=")[1]
        .split("KB")[0]
    )


def ae():
    content = Path("/proc/ax_proc/isp/status").read_text().splitlines()
    pos = next((i + 1 for i, s in enumerate(content) if s.startswith("nIntTime")), None)
    if pos and pos < len(content) and content[pos].split():
        v = content[pos].split()[0]
        if v.isdigit():
            return int(v)
    return -1


def image_stats(frame):
    # Aggregate luminance and adjacent pixel contrast in this call only.
    thumb = frame.resize(320, 240).to_bytes()
    if len(thumb) != 320 * 240 * 3:
        raise RuntimeError("Unexpected sample")
    avg = energy = edge = clip = 0
    for y in range(4, 235, 6):
        for x in range(4, 316, 6):
            j = 3 * (y * 320 + x)
            luma = (thumb[j] + 2 * thumb[j + 1] + thumb[j + 2]) // 4
            avg += luma
            energy += luma * luma
            clip += luma >= 250 or luma <= 5
            edge += abs(thumb[j + 1] - thumb[j + 4]) + abs(thumb[j + 1] - thumb[j + 961])
    count = len(range(4, 235, 6)) * len(range(4, 316, 6))
    avg /= count
    return avg, max(0.0, energy / count - avg**2) ** 0.5, edge / (2 * count), clip * 100 / count


def vin_hz():
    data = Path("/proc/ax_proc/vin/statistics").read_text()
    try:
        return float(data.split("[ITP]")[1].strip().splitlines()[1].split()[5])
    except (IndexError, ValueError):
        return -1


def preview_check(image):
    # No camera. Seed a synthetic RGB tile and check the exact packet bytes.
    import socket
    from ambient_sensor import _preview

    data = bytes(range(256)) * (640 * 480 * 3 // 256)
    frame = image.from_bytes(640, 480, image.Format.FMT_RGB888, data, copy=True)
    packet = b"PZ" + frame.resize(192, 144).to_bytes()
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with left, right:
        left.setblocking(False)
        right.settimeout(0.5)
        _preview(left, b"PZ", frame)
        assert right.recv(len(packet) + 1) == packet


def bench(mode):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        os.setpriority(os.PRIO_PROCESS, 0, 5)
    except OSError:
        pass
    quality = mode.startswith("quality")
    root = HERE.parents[1] / "app" if mode.startswith("candidate") or quality else LIVE
    for f in ("ambient_sensor.py", "pet_vision.py"):
        assert (root / f).is_file() and not (root / f).is_symlink()
    sys.path.insert(0, str(root))
    if mode in ("candidate_pages", "candidate_720", "candidate_trim"):
        import ctypes

        # PR_SET_THP_DISABLE is per-process and disappears on worker exit.
        assert ctypes.CDLL(None).prctl(41, 1, 0, 0, 0) == 0
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine, serve

    class Counter:
        def fileno(self):
            return sys.stdin.fileno()

        def setblocking(self, flag):
            pass

        def send(self, data):
            return len(data)

    class Done(Exception):
        pass

    times = []
    stats = []
    cpu = time.thread_time

    class Meter(Engine):
        def _hands(self, frame, now):
            before = cpu()
            result = super()._hands(frame, now)
            if times:
                self.hand_cpu += cpu() - before
            return result

        def step(self, frame):
            now = time.monotonic()
            if now >= start + 1.45:
                if not times:
                    self.initial = mem()
                    if mode in ("arena", "compact", "candidate_trim"):
                        import ctypes

                        ctypes.CDLL(None).malloc_trim(0)
                    self.start_cpu = time.process_time()
                    self.primary = cpu()
                    self.hand_cpu = 0.0
                times.append(time.monotonic())
                if quality and len(times) % 15 == 0:
                    stats.append(image_stats(frame))
                if times[-1] - times[0] >= 5.3:
                    raise Done
            return super().step(frame)

    m = Meter()
    rate = 20 if mode == "timing" else 60 if mode.endswith("_720") else 30
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=rate, buff_num=3)
    start = time.monotonic()
    try:
        try:
            serve(Counter(), m, cam)
        except Done:
            avg = time.process_time() - m.start_cpu
            main = cpu() - m.primary
            elapsed = times[-1] - times[0]
            gaps = sorted((b - a) * 1000 for a, b in zip(times, times[1:]))
            extra = ()
            if quality:
                extra = (
                    "VINHz",
                    vin_hz(),
                    "Y SD edge clip%",
                    *(round(sum(group) / len(stats), 2) for group in zip(*stats)),
                )
            print(
                "AB20",
                mode,
                "cpu main hands",
                *(round(100 * x / elapsed, 2) for x in (avg, main, m.hand_cpu)),
                "hz",
                round(len(gaps) / elapsed, 2),
                "p95 max",
                round(gaps[math.ceil(0.95 * len(gaps)) - 1], 2),
                round(gaps[-1], 2),
                "PSS THP Dirty pre post",
                *m.initial,
                *mem(),
                "CMM",
                cmm(),
                "exposure",
                ae(),
                *extra,
                flush=True,
            )
        else:
            raise RuntimeError("preempted")
    finally:
        cam.close()
        m.close()
    if mode.startswith("candidate"):
        preview_check(image)


def run(modes):
    sys.path.insert(0, str(DESK / "tools"))
    from verify_buddy import maintenance, UI, read
    from device import DEVICE_OPEN, pressed, lamp, state, counts
    from live import resources
    from pet_local import environment, health

    with maintenance() as pref, DEVICE_OPEN() as touch, resources():
        assert pref.get('mode') in ('local', 'cloud')
        home = state()
        initial = cmm()
        for mode in modes:
            assert mode in CASES
            assert home == state() and not pressed(touch.fileno())
            health()
            env = environment()
            if mode.startswith("quality") or mode in (
                "arena",
                "candidate_arena",
                "candidate_pages",
                "candidate_720",
                "candidate_trim",
            ):
                env["MALLOC_ARENA_MAX"] = "1"
            if mode == "compact":
                env.update(MALLOC_ARENA_MAX="1", MALLOC_MMAP_THRESHOLD_="2097152")
            p = subprocess.Popen(
                [sys.executable, "-IBu", str(HERE), "--child", mode],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            t = time.monotonic()
            try:
                while p.poll() is None:
                    assert (
                        not pressed(touch.fileno())
                        and home == state()
                        and lamp() > 0
                        and counts() > 0
                    )
                    assert read(UI / "buddy.json") == pref and time.monotonic() - t < 23
                    time.sleep(0.12)
            finally:
                p.stdin.close()
                try:
                    p.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            rows = [x for x in p.stdout if x.startswith(b"AB20 ")]
            assert p.returncode == 0 and len(rows) == 1, (mode, p.returncode)
            time.sleep(0.35)
            print(rows[0].decode("ascii").strip(), "residual", cmm() - initial, flush=True)
            assert cmm() <= initial + 4096


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    if sys.argv[1:2] == ["--idle-camera"]:
        run(sys.argv[2:] or CASES[:4])
    elif sys.argv[1:2] == ["--child"] and sys.argv[2] in CASES and not sys.stdin.isatty():
        bench(sys.argv[2])
    else:
        raise SystemExit("use --idle-camera")
