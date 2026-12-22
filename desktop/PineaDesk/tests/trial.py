"""One-shot opt-in validation. Never installed in the final application."""

from pathlib import Path
import os
import sys
import time

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from shell_under_test import run, STATE

OUT = STATE / "trial.log"
CLOCK = time.monotonic
completed = False


def emit(*values):
    with OUT.open('a') as f:
        print(*values, file=f, flush=True)


def exercise(h):
    global completed
    import select

    physical = h.touch
    send = h.output
    timings = []
    start = CLOCK()

    def ms():
        return round((CLOCK() - start) * 1000)

    def track(token, data):
        send(token, data)
        timings.append(ms())

    h.output = track

    class TestTouch:
        def available(self):
            return False

        def read(self):
            nonlocal ready, release, down, observed
            if physical.read()[2]:
                raise RuntimeError("manual contact")
            if CLOCK() - start > 9:
                raise TimeoutError("No UI")
            if h.current.frames:
                if not ready:
                    ready = ms()
                    observed = h.current.proc.pid
                    assert os.getpriority(os.PRIO_PROCESS, observed) == baseline
                # A synthetic tap on the known Go X / benchmark Back button stays
                # inside this session. No events are posted to Linux or other apps.
                if ms() - ready > 250 and not release:
                    x, y = {"minicpm_go": (588, 42), "benchmark": (24, 24), "imu_ahrs": (45, 450)}[
                        name
                    ]
                    if not down:
                        down = ms()
                    if ms() - down < (880 if park else 110):
                        return x, y, 1
                    release = ms()
                    return x, y, 0
                if ms() - ready > 2600:
                    h.current.request_stop()
            return 0, 0, 0

    h.touch = TestTouch()
    park = False
    observed = 0
    emit("rust", bool(h.blitter))
    emit("boot ms", h.boot_ms, "period", round(h.period * 1000, 3), "uart", h.merged)
    baseline = os.getpriority(os.PRIO_PROCESS, 0)

    def vo():
        text = Path("/proc/ax_proc/vo/layer_status").read_text()
        row = (
            text.split(" layer0 info ", 1)[1].split("ADJ-CNT", 1)[1].strip().splitlines()[0].split()
        )
        return int(row[6]), int(row[7])

    first_count = vo()
    for warm in (False, True, True):
        for x, name in [(90, "minicpm_go"), (240, "benchmark")]:
            if warm:
                h.standby.after = 0
                h.standby.maintain()
                h.card(h.index[name])
                if not h.standby.spare:
                    raise RuntimeError("Memory limit")
                pre = h.standby.spare
                if not select.select([pre.sock], [], [], 7)[0]:
                    raise TimeoutError("Warm timeout")
                emit("preload nice", os.getpriority(os.PRIO_PROCESS, pre.proc.pid))
                stat = Path("/proc", str(pre.proc.pid), "smaps_rollup")
                if stat.is_file():
                    emit(
                        "worker KiB",
                        *[
                            s.split()[1]
                            for s in stat.read_text().splitlines()
                            if s.startswith(("Pss:", "Private_Dirty:"))
                        ],
                    )
            time.sleep(0.14)
            if physical.read()[2]:
                raise RuntimeError("Manual touch")
            timings.clear()
            ready = release = down = 0
            assert h.ui.tap(x, 190) == name
            start = CLOCK()
            h.choose(name)
            ret = [n - release for n in timings if n >= release]
            emit(
                name,
                "warm",
                warm,
                "first feedback",
                timings[0],
                "interactive",
                ready,
                "return ms",
                ms() - release,
                "frames",
                len(timings),
                "intro",
                [n for n in timings if n <= ready][:12],
                "exit",
                ret,
                "error",
                h.error,
            )
            if h.error or h.ending or not ready or not release or not ret:
                raise RuntimeError("transition failed")
    saved = 0
    for name, park in (("minicpm_go", True), ("benchmark", False), ("minicpm_go", False)):
        if physical.read()[2]:
            raise RuntimeError("Manual touch")
        timings.clear()
        ready = release = down = observed = 0
        start = CLOCK()
        h.choose(name)
        if h.error or not ready or not release:
            raise RuntimeError("Park test failed")
        if park:
            saved = observed
            assert h.standby.paused and h.standby.paused.proc.pid == saved
            assert h.paused_tile and not h.standby.spare
            before = Path("/proc", str(saved), "stat").read_text().split()[13:15]
            time.sleep(0.5)
            after = Path("/proc", str(saved), "stat").read_text().split()[13:15]
            emit("park idle ticks", sum(map(int, after)) - sum(map(int, before)))
        elif name == "minicpm_go":
            assert observed == saved and not h.standby.paused and not h.paused_tile
        else:
            assert h.standby.paused and h.standby.paused.proc.pid == saved
        emit(
            "park cycle",
            name,
            "pid",
            observed,
            "interactive",
            ready,
            "parked",
            bool(h.standby.paused),
        )
    opt = STATE / "test-imu.once"
    if opt.exists():
        opt.unlink()
        if physical.read()[2]:
            raise RuntimeError("Manual touch")
        timings.clear()
        ready = release = down = observed = 0
        name = "imu_ahrs"
        start = CLOCK()
        h.choose(name)
        if not ready or h.error or h.ending or len(timings) < 12:
            raise RuntimeError("IMU did not produce interactive frames")
        emit("imu interactive", ready, "total frames", len(timings), "exit", ms() - ready - 250)
    h.touch = physical
    emit("calibrated ms", round(h.period * 1000, 4))
    h.output = send
    for direction in ("@next", "@prev"):
        timings.clear()
        h.output = track
        start = CLOCK()
        h.choose(direction)
        emit(direction, timings)
        h.output = send
    h.output = track

    def manual():
        if physical.read()[2]:
            raise RuntimeError("manual contact")

    # Compare identical cached animations, alternating order to reduce drift.
    for legacy in (True, False, False, True):
        manual()
        for action in ("@next", "@prev"):
            manual()
            normal = h.animate

            def former(draw, duration, fast):
                initial = due = CLOCK()
                while CLOCK() - initial < duration:
                    now = CLOCK()
                    if now < due:
                        time.sleep(min(initial + duration, due) - now)
                        continue
                    h.render(fast, draw, min(0.99, (now - initial + 0.017) / duration))
                    due = now + 0.022
                h.render(fast, draw, 1)

            if legacy:
                h.animate = former
            timings.clear()
            start = CLOCK()
            h.choose(action)
            h.animate = normal
            emit("legacy" if legacy else "paced", action, timings)
            time.sleep(0.1)
    # Run a partial drag and a full swipe inside the host only.
    for sign, end, expect in [(-1, 52, 0), (-1, 352, 1), (1, 352, 0)]:
        manual()
        timings.clear()
        start = CLOCK()
        for distance in range(16, end, 25):
            h.drag_to(sign * distance, 1, CLOCK())
            time.sleep(0.012)
        h.settle(sign * end, 0.55)
        assert (
            h.page == expect
            and not h.drag
            and h.ui.page == expect
            and h.buffer == h.home_image.tobytes()
        )
        emit("swipe", expect, len(timings), "frames")
    assert h.ui.tap(90, 190) == "minicpm_go"
    manual()
    h.output = send
    for dt in (0.08, 0.8):
        h.highlight(89, 185, dt)
        assert h.buffer != h.home_image.tobytes()
        time.sleep(0.07)
    h.home()
    h.choose(h.ui.tap(586, 54))
    assert h.ui.settings and h.ui.metrics["available"]
    manual()
    time.sleep(0.35)
    h.choose(h.ui.tap(48, 44))
    assert not h.ui.settings and h.ui.tap(90, 190) == "minicpm_go"
    manual()
    t = CLOCK()
    if not physical.available(65):
        emit("touch wait ms", round(1000 * (CLOCK() - t)))
    manual()
    # Inject touch only through this hosted session. A real camera, microphone,
    # cloud upload or Linux input device is never used by the overlay check.
    from overlay import Overlay
    import lens

    old_overlay = h.overlay
    marker = []

    class LensTouch:
        def available(self):
            return True

        def read(self):
            manual()
            if CLOCK() - start > 9:
                raise TimeoutError("Lens session")
            if not h.current.frames:
                return 0, 0, 0
            if not marker:
                marker.append(CLOCK())
            age = CLOCK() - marker[0]
            if 0.2 < age < 1.04:
                return 617, 251, 1
            if h.overlay.active:
                if len(marker) == 1:
                    marker.append("preview")
                if 1.36 < age < 1.52:
                    return 31, 83, 1  # select Back on the preview
                if 1.8 < age < 1.98 and h.overlay.lens.mode == "review":
                    return 554, 332, 1
                if h.overlay.lens.mode == "dispatch" and len(marker) == 2:
                    marker.append("sent")
            if age > 4:
                h.current.request_stop()
            return 0, 0, 0

    h.overlay = Overlay({"overlay": True})
    h.touch = LensTouch()
    try:
        start = CLOCK()
        h.choose("benchmark")
        emit("overlay back", marker[1:], "error", h.error)
        if h.error or len(marker) < 2:
            raise RuntimeError("Lens not ready")
    finally:
        h.touch = physical
        h.overlay = old_overlay
        h.home()
    end_count = vo()
    emit("received", end_count[0] - first_count[0], "discarded", end_count[1] - first_count[1])
    emit("PASS", os.getpid())
    completed = True


if __name__ == "__main__":
    plan = STATE / "trial.once"
    if plan.exists():
        plan.unlink()
        try:
            run(exercise)
        except BaseException as e:
            # A later foreground switch can signal this process long after PASS.
            # It must not write into the next trial's report.
            if not completed:
                emit("FAIL", type(e).__name__)
            raise
    else:
        run()
