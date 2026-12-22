"""Aggregate worker profile. Same idle, exclusive camera and cleanup guards as v20."""

from pathlib import Path
import os, sys, time, math, resource, re, statistics

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import ambient_camera_benchmark as ab

TRIAL = ("base", "capture", "final", "verify", "camera")


def sample():
    isp = next(
        p
        for p in Path("/proc/self/task").iterdir()
        if (p / "comm").read_text().strip() == "ISP_RUN_0"
    )

    def usage():
        v = (isp / "stat").read_text().split()
        return (int(v[13]) + int(v[14])) / os.sysconf("SC_CLK_TCK")

    return usage


def inspect():
    lines = Path("/proc/ax_proc/isp/info").read_text().splitlines()
    return tuple(
        next(lines[i + 1].split()[idx] for i, s in enumerate(lines) if s.startswith(k))
        for k, idx in (("pipeId", 3), ("aeId", 4), ("awbId", 4))
    )


def bench(which):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setpriority(os.PRIO_PROCESS, 0, 5)
    quality = which.startswith("q_")
    mode = which.removeprefix("q_")
    sys.path.insert(0, str(HERE.parents[1] / "app"))
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine, serve, Capture

    class Counter:
        def fileno(self):
            return sys.stdin.fileno()

        def setblocking(self, flag):
            pass

        def send(self, data):
            return len(data)

    class Done(BaseException):
        pass

    times, stats, rcost, hcost, rwall = [], [], [], [], []
    loads = []
    cpu = time.thread_time
    now = time.monotonic

    class Reader(Capture):
        def configure(self):
            if mode == "base":
                return
            super().configure()
            if mode == "capture":
                self.frames = None

        def read(self, block_ms):
            before = now()
            start = cpu()
            if mode == "verify":
                self.verify = 1
            frame = super().read(block_ms)
            if times:
                rcost.append(cpu() - start)
                rwall.append(now() - before)
            return frame

    class Meter(Engine):
        def _hands(self, frame, t):
            begin = cpu()
            result = super()._hands(frame, t)
            if times:
                hcost.append(cpu() - begin)
            return result

        def step(self, frame):
            t = now() - opened
            if t >= 4.4:
                if not times:
                    self.isp = sample()
                    self.s = self.isp()
                    self.proc = time.process_time()
                    self.thread = cpu()
                times.append(now())
                if len(times) % 21 == 18:
                    top = Path("/proc/ax_proc/npu/top").read_text()
                    values = re.findall(r"utilization:(\d+)%", top)
                    if values:
                        loads.append(list(map(int, values)))
                if quality and len(times) % 15 == 0:
                    stats.append(ab.image_stats(frame))
                if times[-1] - times[0] >= 6:
                    raise Done
            if mode != "camera":
                return super().step(frame)

    m = Meter()
    cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
    opened = now()
    reader = Reader(cam)
    try:
        try:
            serve(Counter(), m, reader)
        except Done:
            vals = (
                time.process_time() - m.proc,
                cpu() - m.thread,
                m.isp() - m.s,
                sum(rcost),
                sum(hcost),
            )
            dt = times[-1] - times[0]
            gaps = sorted((b - a) * 1000 for a, b in zip(times, times[1:]))
            assert cam.get_channel() == 0
            report = (
                which,
                reader.paced,
                reader.retries,
                "view",
                reader.frames is not None,
                *inspect(),
                "cpu/main/isp/read/hand",
                *(round(100 * x / dt, 2) for x in vals),
                "hz",
                round(len(gaps) / dt, 2),
                "gap95/max",
                round(gaps[math.ceil(0.95 * len(gaps)) - 1], 2),
                round(gaps[-1], 2),
                "readMax",
                round(max(rwall) * 1000, 1),
                "PSS",
                ab.mem()[0],
                "CMM",
                ab.cmm(),
                "AE",
                ab.ae(),
                "VIN",
                ab.vin_hz(),
                "vnpuMedian",
                *(statistics.median(x) for x in zip(*loads)),
                "quality",
                *(round(sum(s) / len(stats), 2) for s in zip(*stats)),
            )
        else:
            raise RuntimeError("preempted")
    finally:
        restored = reader.release()
        cam.close()
        m.close()
    print("AB20", "AB23", *report, "restored", restored, flush=True)
    assert (
        restored
        and reader.paced == (mode != "base")
        and (reader.frames is not None) == (mode not in ("base", "capture"))
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    ab.CASES = tuple(p + s for p in ("", "q_") for s in TRIAL)
    ab.HERE = HERE
    if sys.argv[1:2] == ["--idle-camera"]:
        sys.path[:0] = [str(ab.DESK / "tools"), str(ab.LIVE)]
        import verify_buddy
        import pet_local

        env = pet_local.environment
        pet_local.environment = lambda: dict(env(), MALLOC_ARENA_MAX="1")
        assert all(x in ab.CASES for x in sys.argv[2:])
        flag = Path("/proc/ax_proc/npu/enable")
        old = flag.read_text().strip()
        assert old in ("0", "1")
        try:
            if old == "0":
                flag.write_text("1\n")
            ab.run(sys.argv[2:] or ["base", "final", "final", "base"])
        finally:
            if old == "0":
                flag.write_text("0\n")
            assert flag.read_text().strip() == old
    elif sys.argv[1:2] == ["--child"] and sys.argv[2] in ab.CASES and not sys.stdin.isatty():
        bench(sys.argv[2])
    else:
        raise SystemExit("use --idle-camera")
