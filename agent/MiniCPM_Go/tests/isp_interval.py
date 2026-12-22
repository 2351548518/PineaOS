"""Measure the AX ISP's own sleep setting on the paired OS04D10.

python3 -IBu tests/isp_interval.py --idle-camera base
python3 -IBu tests/isp_interval.py --idle-camera base 2 8 base

The default is read only. Each requested setting runs in a new leased worker.
Only aggregate counters are returned. Images, events and labels stay private.
"""

from pathlib import Path
import ctypes as ct
import math
import os
import stat
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import ambient_camera_benchmark as ab

MODES = {"base": None, "2": 2, "8": 8}
AX = Path("/proc/ax_proc/isp")
STATE = Path("/run/pineadesk")


def isp_info():
    lines = (AX / "info").read_text().splitlines()

    def value(field, kind):
        for i, line in enumerate(lines[:-1]):
            cols = line.split()
            if field in cols:
                return kind(lines[i + 1].split()[cols.index(field)])
        raise RuntimeError("missing " + field)

    return value("runCnt", int), value("runTime[us]", int), value("curtFps", float)


def isp_thread():
    return next(
        p
        for p in Path("/proc/self/task").iterdir()
        if (p / "comm").read_text().strip() == "ISP_RUN_0"
    )


def task_cpu(task):
    head = (task / "stat").read_text().rsplit(")", 1)[1].split()
    total = (int(head[11]) + int(head[12])) / os.sysconf("SC_CLK_TCK")
    try:
        rt, wait, _ = map(int, (task / "schedstat").read_text().split()[:3])
    except (ValueError, OSError):
        rt = wait = 0
    return total, rt, wait


class Sleep:
    """Bind only the ISP 4.0.39 pipe 0 millisecond APIs, never kernel knobs."""

    def __init__(self):
        lib = ct.CDLL("/opt/lib/libax_proton.so")
        self.get = lib.AX_ISP_GetThreadSleep
        self.get.argtypes = [ct.c_uint8, ct.POINTER(ct.c_uint32)]
        self.get.restype = ct.c_int32
        self.set = lib.AX_ISP_SetThreadSleep
        self.set.argtypes = [ct.c_uint8, ct.c_uint32]
        self.set.restype = ct.c_int32
        self.original = self.read()
        self.touched = False
        self.rc = 0

    def read(self):
        value = ct.c_uint32()
        if self.get(0, ct.byref(value)) != 0:
            raise RuntimeError("ISP read rejected")
        return value.value

    def apply(self, requested):
        if requested is None or requested == self.original:
            return
        assert requested in (2, 8)
        self.touched = True
        self.rc = self.set(0, requested)

    def restore(self):
        if not self.touched:
            return True
        # Always attempt rollback even if a readback failed during the test.
        rc = self.set(0, self.original)
        return self.read() == self.original and (rc == 0 or self.rc != 0)


def bench(mode, requested, policy_type, label, unit):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setpriority(os.PRIO_PROCESS, 0, 5)
    sys.path.insert(0, str(HERE.parents[1] / "app"))
    from maix import camera, image, comm, key

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    from ambient_sensor import Engine, serve, Capture

    class Link:
        def fileno(self):
            return sys.stdin.fileno()

        def setblocking(self, flag):
            pass

        def send(self, data):
            return len(data)

    class Done(BaseException):
        pass

    now = time.monotonic
    ticks = []
    reads = []
    policy = None

    class Reader(Capture):
        def read(self, block_ms):
            begin = now()
            frame = super().read(block_ms)
            if ticks:
                reads.append((now() - begin) * 1000)
            return frame

    class Meter(Engine):
        def step(self, frame):
            nonlocal policy
            t = now()
            if policy is None and t - opened >= 3.6 and reader.paced:
                assert cam.get_channel() == 0 and reader.frames is not None
                assert (STATE / "buddy-pause").read_text() == "buddy-live"
                assert 19.7 <= isp_info()[2] <= 20.3
                policy = policy_type()
                policy.apply(requested)
                self.switch_at = now()
            if policy is None and t - opened > 6:
                raise RuntimeError("unpaced")
            if policy is not None and t - self.switch_at >= 1.0:
                if not ticks:
                    self.effective = policy.read()
                    self.task = isp_thread()
                    self.ae = ab.ae()
                    self.info = isp_info()
                    self.start = task_cpu(self.task)
                    self.primary = time.thread_time()
                    self.proc = time.process_time()
                ticks.append(now())
                if ticks[-1] - ticks[0] >= 6:
                    raise Done
            return super().step(frame)

    cam = reader = None
    meter = Meter()
    try:
        cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
        opened = now()
        reader = Reader(cam)
        try:
            serve(Link(), meter, reader)
        except Done:
            dt = ticks[-1] - ticks[0]
            proc = time.process_time() - meter.proc
            main = time.thread_time() - meter.primary
            end_ticks, end_ns, end_wait = task_cpu(meter.task)
            t0, ns0, wait0 = meter.start
            run, runtime, fps = isp_info()
            assert reader.paced and reader.frames is not None and cam.get_channel() == 0
            gaps = sorted(1000 * (y - x) for x, y in zip(ticks, ticks[1:]))
            measured = policy.read()
            report = (
                mode,
                unit + "_orig/current/end",
                policy.original,
                meter.effective,
                measured,
                "rc",
                policy.rc,
                "cpu/main/isp",
                *(round(100 * x / dt, 2) for x in (proc, main, end_ticks - t0)),
                "sched_pct/wait_ms",
                round((end_ns - ns0) / 1e7 / dt, 2) if end_ns > ns0 else "-",
                round((end_wait - wait0) / 1e6, 2) if end_ns > ns0 else "-",
                "runCnt_delta/hz/us_last",
                run - meter.info[0],
                round((run - meter.info[0]) / dt, 2),
                runtime,
                "sensor/VIN",
                fps,
                ab.vin_hz(),
                "AE_start/end",
                meter.ae,
                ab.ae(),
                "hand_hz",
                round(len(gaps) / dt, 2),
                "p95/max/readMax_ms",
                round(gaps[math.ceil(0.95 * len(gaps)) - 1], 2),
                round(gaps[-1], 2),
                round(max(reads), 2),
                "PSS",
                ab.mem()[0],
                "CMM",
                ab.cmm(),
            )
        else:
            raise RuntimeError("preempted")
    finally:
        try:
            reset = policy is None or policy.restore()
        finally:
            try:
                camera_reset = reader is None or reader.release()
            finally:
                try:
                    if cam is not None:
                        cam.close()
                finally:
                    meter.close()
        assert reset and camera_reset
    print("AB20", label, *report, "restored", reset, flush=True)


def main(script=HERE, cases=MODES, policy_type=Sleep, label="ISP24", unit="ms"):
    if not __debug__ or sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:2] == ["--idle-camera"]:
        modes = sys.argv[2:] or ["base"]
        assert all(x in cases for x in modes)
        sys.path[:0] = [str(ab.DESK / "tools"), str(ab.LIVE)]
        import verify_buddy
        import pet_local

        env = pet_local.environment
        pet_local.environment = lambda: dict(env(), MALLOC_ARENA_MAX="1")
        ab.HERE = script
        ab.CASES = tuple(cases)
        ab.run(modes)
    elif (
        len(sys.argv) == 3
        and sys.argv[1] == "--child"
        and sys.argv[2] in cases
        and stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode)
        and (STATE / "buddy-pause").read_text() == "buddy-live"
    ):
        mode = sys.argv[2]
        bench(mode, cases[mode], policy_type, label, unit)
    else:
        raise SystemExit("use --idle-camera [base 2 8 base]")


if __name__ == "__main__":
    main()
