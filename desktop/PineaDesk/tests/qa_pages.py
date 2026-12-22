"""Opt-in horizontal page profiling on the paired idle panel, with the companion active.

No changes to the launcher, settings, media or applications. Live tests begin on
the first desktop page. Counts are VO submissions, not photographed scanouts.
"""

from pathlib import Path
import json
import math
import os
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
APP = Path("/maixapp/apps/pinea_desk")
Y = 253
STEPS = 30
PERIOD = 0.012
POLL = 0.004
DRAG = STEPS * PERIOD
TAIL = 0.17
clock = time.monotonic


def require(value, why):
    if not value:
        raise RuntimeError(why)


def clear_lane():
    from desktop_ui import Desktop
    from buddy_ui import hit

    d = Desktop()
    for i in range(8):
        d._tile(None, {"id": str(i)}, i)
    for y in range(Y - 2, Y + 3):
        for x in range(100, 541):
            require(
                not any(t <= y < b and l <= x < r for (l, t, r, b), _ in d._hits),
                "Changed app layout",
            )
            require(not hit(x, y, False) and not hit(x, y, True), "Changed pet layout")


def x_at(i, reverse):
    x = round(540 - 440 * i / (STEPS - 1))
    return 640 - x if reverse else x


def samples(rows, lift):
    # rows contain seconds from first down and the received-frame counter.
    stamps = []
    gaps = []
    last = None
    missed = 0
    prev = rows[0][1]
    at_up = prev
    for t, n in rows:
        require(n >= prev and n > 0, "VO layer reset")
        if t <= lift:
            at_up = n
        if n > prev:
            stamps.append(t)
            # A jump cannot be converted into multiple exact timing samples.
            if n - prev == 1 and last is not None:
                gaps.append((t - last) * 1000)
            missed += n - prev - 1
            last = t
        prev = n
    require(
        at_up - rows[0][1] >= 3 and gaps, "No page motion, edge of grid or companion panel open"
    )
    return dict(
        first_ms=round(stamps[0] * 1000, 1),
        drag_ms=round(lift * 1000, 1),
        drag_frames=at_up - rows[0][1],
        frames=prev - rows[0][1],
        unobserved=missed,
        max_poll_ms=round(1000 * max(b[0] - a[0] for a, b in zip(rows, rows[1:])), 1),
        gaps=gaps,
    )


def summary(runs):
    gaps = sorted(v for r in runs for v in r["gaps"])
    q = lambda a: round(gaps[math.ceil(len(gaps) * a) - 1], 1)
    return dict(
        drag_fps=round(
            1000 * sum(r["drag_frames"] for r in runs) / sum(r["drag_ms"] for r in runs), 1
        ),
        first_ms=round(statistics.median(r["first_ms"] for r in runs), 1),
        gap_p50_ms=q(0.5),
        gap_p95_ms=q(0.95),
        max_gap_ms=q(1),
        over_40ms=sum(d > 40 for d in gaps),
        intervals=len(gaps),
        unobserved=sum(r["unobserved"] for r in runs),
        max_poll_ms=max(r["max_poll_ms"] for r in runs),
    )


def profile(pet_panel=False):
    require(
        sys.platform == "linux" and os.getuid() == 0 and APP.is_dir(), "Use paired board as root"
    )
    sys.path[:0] = [str(APP), str(ROOT / "tests")]
    from device import only, state, lamp, counts, PENDING, remaining, call
    from gestures import DEVICE, verify, pressed, frame, coordinate, CONTACT
    from buddy_io import UI, BUSY, STATE, read, MediaLease
    from pacing import refresh_rate

    clear_lane()
    who = only("pinea_desk")
    require(who, "No exclusive desktop owner")
    pid = who[0]
    proc = Path("/proc", str(pid))
    label = f"{pid} home"
    require("pineadesk.service" in (proc / "cgroup").read_text(), "Not a system desktop")
    pref = read(UI / "buddy.json")
    require(pref in ({"mode": "cloud"}, {"mode": "local"}), "Companion not enabled")

    def ready():
        return state() == label and not PENDING.exists() and BUSY.exists()

    def guard():
        require(ready() and only("pinea_desk") == who and not remaining(), "Foreground changed")
        lease = read(UI / ".buddy-media")
        require(
            lease and lease == MediaLease().token_at_path() and lease[2] == str(pid),
            "Companion not active",
        )
        require(
            read(UI / "buddy.json") == pref and not (STATE / "buddy-pause").exists(), "Mode changed"
        )
        require(
            not any(job["state"] == "running" for job in call("background")["jobs"]), "Activity"
        )
        require(lamp() > 0 and counts() > 0, "No display")

    def ticks():
        cols = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
        require(cols[19] == who[1], "Desktop restarted")
        return int(cols[11]) + int(cols[12])

    def idle(seconds):
        end = clock() + seconds
        while clock() < end:
            require(ready() and not pressed(fd), "User active")
            time.sleep(0.04)

    def run(reverse):
        guard()
        idle(0.21)
        prev = counts()
        rows = [(0.0, prev)]
        started = clock()
        due = started
        step = 0
        down = False
        lift = None
        try:
            while True:
                now = clock()
                if not lift and now >= started + step * PERIOD:
                    require(ready() and pressed(fd) == down, "Takeover or another application")
                    if step == STEPS:
                        frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])
                        down = False
                        lift = clock() - started
                    else:
                        a, b = coordinate(x_at(step, reverse), Y)
                        events = [(3, 47, 0)]
                        if not step:
                            events.extend(
                                [
                                    (1, CONTACT, 1),
                                    (3, 57, 1),
                                    (3, 48, 7),
                                    (3, 58, 45),
                                    (3, 53, a + 1),
                                    (3, 54, b + 1),
                                ]
                            )
                        down = True
                        frame(fd, [*events, (3, 53, a), (3, 54, b)])
                        step += 1
                n = counts()
                age = clock() - started
                rows.append((age, n))
                if lift and age >= lift + TAIL:
                    break
                due += POLL
                now = clock()
                if due < now:
                    due = now
                if due > now:
                    time.sleep(due - now)
        finally:
            if down:
                frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])
        require(lamp() > 0 and ready() and not pressed(fd), "Interrupted")
        return samples(rows, lift)

    with open(DEVICE, "r+b", buffering=0) as device:
        fd = device.fileno()
        verify(fd)
        # The previous interactive test may have just released maintenance.
        # Allow only the companion lease to reappear. Never wait through input.
        deadline = clock() + 10
        while not BUSY.exists() and clock() < deadline:
            require(not pressed(fd) and state() == label and not PENDING.exists(), "User active")
            time.sleep(0.075)
        require(BUSY.exists(), "Companion did not resume after maintenance")
        idle(2.1)
        guard()
        print("renderer", pid, "panel_hz", refresh_rate(), "pet", pref["mode"], flush=True)
        if pet_panel:
            from gestures import dispatch, path_for
            from buddy_ui import hit

            a, b = (399, 89), (575, 48)
            require(
                hit(*a, False) == "open" and hit(*a, True) is None and hit(*b, True) == "close",
                "Panel geometry changed",
            )

            def tap(pos):
                guard()
                dispatch(
                    fd,
                    path_for(pos),
                    0.13,
                    ready,
                    lambda: require(pressed(fd), "Contact interrupted"),
                )

            tap(a)
            idle(0.9)
            begin = counts()
            start = clock()
            cpu = ticks()
            idle(4)
            dt = clock() - start
            elapsed = ticks() - cpu
            frames = counts() - begin
            require(frames >= 12, "No sustained panel update")
            tap(b)
            idle(0.8)
            n = counts()
            idle(1.5)
            quiet = counts() - n
            guard()
            print(
                "companion seconds",
                round(dt, 2),
                "submissions",
                frames,
                "desktop_cpu_pct",
                round(elapsed * 100 / os.sysconf("SC_CLK_TCK") / dt, 2),
                "after_close",
                quiet,
            )
            require(quiet < 12, "Check companion exit")
            return
        start = clock()
        cpu = ticks()
        runs = []
        for i in range(8):
            row = run(i % 2 == 1)
            runs.append(row)
            print(
                i + 1,
                "prev" if i % 2 else "next",
                row["drag_frames"],
                "drag frames",
                row["first_ms"],
                "first ms",
                round(max(row["gaps"]), 1),
                "max gap ms",
                flush=True,
            )
        cpu_percent = round((ticks() - cpu) * 100 / os.sysconf("SC_CLK_TCK") / (clock() - start), 1)
        guard()
        pss = next(
            int(s.split()[1])
            for s in (proc / "smaps_rollup").read_text().splitlines()
            if s.startswith("Pss:")
        )
        print("first_pair", json.dumps(summary(runs[:2])))
        print("repeat", json.dumps(summary(runs[2:])))
        print("renderer_one_core_pct", cpu_percent, "pss_kib", pss, flush=True)


def self_test():
    sys.path.insert(0, str(ROOT / "app"))
    clear_lane()
    assert x_at(0, True) == 100 and x_at(STEPS - 1, True) == 540
    a = samples([(0.0, 1), (0.016, 2), (0.032, 3), (0.048, 4), (0.100, 5), (0.14, 7)], 0.075)
    totals = summary([a])
    assert totals["drag_fps"] == 40 and totals["gap_p50_ms"] == 16 and totals["gap_p95_ms"] == 52
    assert totals["unobserved"] == 1 and totals["over_40ms"] == 1
    for bad in [[(0, 10), (0.01, 0)], [(0, 1), (0.1, 1)]]:
        try:
            samples(bad, 0.1)
        except RuntimeError:
            continue
        raise AssertionError("Invalid sample accepted")
    print("PASS grid seam, direction, dropped samples, timing, idle and VO reset guards")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif __debug__ and sys.argv[1:] == ["--idle-pages"]:
        profile()
    elif __debug__ and sys.argv[1:] == ["--idle-pet-panel"]:
        profile(True)
    else:
        raise SystemExit("Use --self-test, --idle-pages or --idle-pet-panel")
