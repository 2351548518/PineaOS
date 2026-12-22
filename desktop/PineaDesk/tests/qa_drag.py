"""Keep an empty desktop lane pressed across the sensor heartbeat deadline."""

import sys, time, os
from pathlib import Path


def run():
    base = Path(__file__).resolve().parents[1]
    sys.path[:0] = [
        str(base / "tests"),
        "/maixapp/apps/pinea_desk",
        str(base.parent / "projects/MiniCPM_Go/tests"),
    ]
    import ambient_monitor as sensor
    import qa_pages as pages
    from device import only, remaining, call, PENDING, lamp, counts
    from buddy_io import MediaLease
    from gestures import DEVICE, verify, pressed, coordinate, frame, CONTACT

    pages.clear_lane()
    desk = sensor.home()
    worker = sensor.find(desk)
    birth, initial = sensor.stat(worker)
    lease = MediaLease().token_at_path()
    assert lease and lease[2] == desk.name
    token = only("pinea_desk")
    assert int(desk.name) == token[0] and "pineadesk.service" in (desk / "cgroup").read_text()
    assert not any(j["state"] == "running" for j in call("background")["jobs"])

    def valid():
        return (
            sensor.home() == desk
            and not PENDING.exists()
            and worker.exists()
            and MediaLease().token_at_path() == lease
        )

    with open(DEVICE, "r+b", buffering=0) as touch:
        fd = touch.fileno()
        verify(fd)

        def quiet(duration):
            until = time.monotonic() + duration
            while time.monotonic() < until:
                assert not pressed(fd) and valid()
                time.sleep(0.065)

        quiet(2.0)
        assert not remaining() and only("pinea_desk") == token
        before = counts()
        assert before and lamp() > 0
        points = [coordinate(340 - round(63 * (1 - abs(k - 35) / 35)), pages.Y) for k in range(71)]
        # Fixed QA lane only. Do not change the app's 1.3 s action budget.
        down = False
        start = time.monotonic()
        try:
            for i, (a, b) in enumerate(points):
                assert valid() and pressed(fd) == down
                events = [(3, 47, 0)]
                if not i:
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
                time.sleep(max(0, start + 8.5 * (i + 1) / len(points) - time.monotonic()))
        finally:
            if down:
                frame(fd, [(3, 47, 0), (3, 57, -1), (1, CONTACT, 0)])
        quiet(3.4)
        assert valid() and sensor.find(desk) == worker
        after, ticks = sensor.stat(worker)
        assert after == birth and ticks > initial and counts() > before and lamp() > 0
        print("PASS 8.5s drag, same renderer and companion PID/birth, media lease unchanged")


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0 or sys.argv[1:] != ["--idle-drag"]:
        raise SystemExit(2)
    run()
