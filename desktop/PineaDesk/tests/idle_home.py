"""Measure the existing home session through /proc without reading media or app content."""

import sys

if sys.argv[1:] != ["--idle"] or not __debug__:
    raise SystemExit("use --idle")
import time, os
from pathlib import Path


def status():
    s = Path("/run/pineadesk/state").read_text().strip().split()
    assert s[1:] == ["home"] and not Path("/run/pineadesk/buddy-pause").exists()
    return s[0]


desk = status()


def sample():
    out = {}
    for cmd in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            st = cmd.with_name("stat").read_text().rsplit(")", 1)[1].split()
            if cmd.parent.name == desk:
                k = "desktop"
            elif st[1] == desk:
                argv = cmd.read_bytes().split(b"\0")
                if b"@idle" in argv:
                    k = "spare"
                elif any(a.endswith(b"/ambient_sensor.py") for a in argv):
                    k = "companion"
                else:
                    continue
            else:
                continue
            mem = cmd.with_name('smaps_rollup')
            pss = (
                next(
                    (
                        int(l.split()[1])
                        for l in mem.read_text().splitlines()
                        if l.startswith("Pss:")
                    ),
                    0,
                )
                if mem.exists()
                else 0
            )
            rss = (
                int(cmd.with_name("statm").read_text().split()[1])
                * os.sysconf("SC_PAGE_SIZE")
                // 1024
            )
            cs = int(
                next(
                    l.split()[1]
                    for l in cmd.with_name("status").read_text().splitlines()
                    if l.startswith("voluntary_ctxt_switches:")
                )
            )
            out[k] = (cmd.parent.name, int(st[11]) + int(st[12]), pss, rss, cs)
        except (OSError, ValueError):
            pass
    return out


a = sample()
t = time.monotonic()
for i in range(20):
    time.sleep(0.5)
    assert status() == desk
b = sample()
dt = time.monotonic() - t
for k, (pid, ticks, pss, rss, cs) in b.items():
    if k in a and a[k][0] == pid:
        print(
            k,
            "main sleeps/s",
            round((cs - a[k][4]) / dt, 1),
            "PSS MiB",
            round(pss / 1024, 1),
            "RSS",
            round(rss / 1024, 1),
            "CPU single core %",
            round(100 * (ticks - a[k][1]) / os.sysconf("SC_CLK_TCK") / dt, 1),
        )
print("Window", round(dt, 1), "s CPU count", os.cpu_count())
assert "desktop" in a and "desktop" in b and a["desktop"][0] == b["desktop"][0]
if set(a) != set(b) or any(a[k][0] != b[k][0] for k in a):
    raise RuntimeError("Processes changed during sample. Wait until the home session settles.")
print("PSS total MiB", round(sum(x[2] for x in b.values()) / 1024, 1))
