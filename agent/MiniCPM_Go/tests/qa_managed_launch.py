"""Measure managed live launches with a private frame sink. Never log pixels or send a key."""

import sys, time, os, json, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), "/maixapp/apps/pinea_desk"]
import release_service_isolation as check
import session


class Idle:
    def read(self):
        return (0, 0, False)

    def available(self):
        return False

    def read_idle(self):
        time.sleep(0.020)
        return self.read()


def launch(entry):
    mark = check.idle()
    assert not os.path.lexists("/run/pineadesk/go-handoff")
    check_start = session.go_native53
    native = entry == "native"
    if entry == "fallback":
        session.go_native53 = lambda _: False
    t = time.monotonic()
    samples = []

    def receive(op, buf):
        if not samples:
            samples.append(round((time.monotonic() - t) * 1000, 2))

    try:
        with session.Session("minicpm_go") as s:
            s.activity_page = {"tools": "@ai", "background": True}.get(entry, False)
            touch = Idle()
            proc = Path("/proc") / str(s.proc.pid)
            while time.monotonic() - t < 9:
                assert s.step(receive, touch, 0.04), ("unexpected exit", entry, s.frames)
                if samples and time.monotonic() - t >= samples[0] * 0.001 + 0.85:
                    break
            assert samples and s.ready and s.frames >= 1
            name = (proc / "exe").resolve().name
            maps = (proc / "maps").read_text()
            assert (name == "go-ui53") == native, (entry, name)
            if native:
                assert "libpython" not in maps and "PIL/" not in maps and s.frames >= 2
            else:
                assert "python" in name and "libpython" in maps
            status = (proc / "status").read_text().splitlines()
            rss = next(int(x.split()[1]) for x in status if x.startswith("VmRSS:"))
            pss = next(
                int(x.split()[1])
                for x in (proc / "smaps_rollup").read_text().splitlines()
                if x.startswith("Pss:")
            )
            record = dict(
                entry=entry,
                exe=name,
                first_ms=samples[0],
                rss_KiB=rss,
                pss_KiB=pss,
                frames=s.frames,
            )
            s.request_stop()
            while s.step(receive, touch, 0.05):
                pass
            assert s.proc.wait(timeout=4) == 0
            assert check.idle() == mark
            print(json.dumps(record), flush=True)
            return record
    finally:
        session.go_native53 = check_start


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    assert session.go_native53(session.APPS / "minicpm_go")
    allrows = []
    for _ in range(3):
        for entry in ("native", "fallback"):
            allrows.append(launch(entry))
    for entry in ("background", "tools"):
        launch(entry)
    for entry in ("native", "fallback"):
        print(
            entry,
            "median",
            json.dumps(
                {
                    k: statistics.median(r[k] for r in allrows if r["entry"] == entry)
                    for k in ("first_ms", "rss_KiB", "pss_KiB")
                }
            ),
        )
