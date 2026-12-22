"""Explicitly opt in on an idle paired board. No images, recognition results or audio logged."""

import os, sys, time, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parent / "desk/tools"), str(ROOT / "app")]
from activate import idle
from device import lamp, counts, pressed, DEVICE_OPEN, state
from pet_local import Feed
from live import BUSY


def cmm():
    return int(re.search(r"used=(\d+)KB", Path("/proc/ax_proc/mem_cmm_info").read_text())[1])


def stats(pid):
    p = Path("/proc") / str(pid)
    row = (p / "stat").read_text().split(") ")[1].split()
    return (int(row[11]) + int(row[12])) / os.sysconf("SC_CLK_TCK"), next(
        int(line.split()[1])
        for line in (p / "smaps_rollup").read_text().splitlines()
        if line.startswith("Pss:")
    )


def measure(mode, seconds=2):
    token = idle()
    before = cmm()
    prev = counts()
    start = time.monotonic()
    first = 0
    n = 0
    with DEVICE_OPEN() as fd:
        feed = Feed(mode)
        proc = feed.proc
        try:
            while time.monotonic() - start < 12:
                now = time.monotonic()
                assert state() == str(token[0]) + " home" and not pressed(fd.fileno())
                assert lamp() > 0 and counts() >= prev > 0
                pair = feed.poll(now)
                if pair:
                    assert len(pair[1]) == 320 * 240 * 3
                    if not first:
                        first = now
                        cpu, pss = stats(proc.pid)
                        high = cmm()
                    else:
                        n += 1
                    if now - first >= seconds:
                        finish, endpss = stats(proc.pid)
                        break
                time.sleep(0.009)
            else:
                raise RuntimeError("Timed out")
        finally:
            feed.close()
    time.sleep(0.28)
    print(
        json.dumps(
            dict(
                mode=mode,
                first_ms=round(1000 * (first - start)),
                fps=round(n / (now - first), 2),
                cpu_pct=round((finish - cpu) * 100 / (now - first), 1),
                pss_mib=round(endpss / 1024, 2),
                cmm_mib=round((high - before) / 1024, 1),
                residual_kib=cmm() - before,
                rc=proc.returncode,
            )
        ),
        flush=True,
    )
    assert proc.returncode == 0 and not BUSY.exists() and idle() == token and cmm() <= before + 256


if __name__ == "__main__":
    import pet_vision, pet_world

    if not __debug__ or sys.argv[1:2] != ["--camera"] or len(sys.argv) < 3:
        raise SystemExit("explicit --camera MODE")
    for mode in sys.argv[2:]:
        assert mode in pet_vision.MODES or mode in pet_world.MODES
        measure(mode)
