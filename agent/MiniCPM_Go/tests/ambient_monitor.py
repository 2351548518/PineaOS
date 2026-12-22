"""Observe a running home screen without starting camera, reading pixels or changing models."""

import argparse
import os
from pathlib import Path
import re
import signal
import statistics
import time

PROC = Path("/proc")
AX = PROC / "ax_proc"
STATE = Path("/run/pineadesk/state")
SCALE = os.sysconf("SC_CLK_TCK")


def home():
    cols = STATE.read_text().split()
    if len(cols) != 2 or cols[1] != "home" or STATE.with_name("buddy-pause").exists():
        raise RuntimeError("home inactive")
    return PROC / cols[0]


def find(root):
    candidates = []
    for folder in PROC.glob("[0-9]*"):
        try:
            if (folder / "stat").read_text().rsplit(")", 1)[1].split()[1] != root.name:
                continue
            args = (folder / "cmdline").read_bytes().split(b"\0")
        except (OSError, IndexError):
            continue
        if b"/maixapp/apps/minicpm_go/ambient_sensor.py" in args:
            candidates.append(folder)
    if len(candidates) != 1:
        raise RuntimeError("companion inactive")
    return candidates[0]


def stat(folder):
    v = (folder / "stat").read_text().rsplit(")", 1)[1].split()
    return int(v[19]), int(v[11]) + int(v[12])


def pss(folder):
    return (
        int(
            next(
                line.split()[1]
                for line in (folder / "smaps_rollup").read_text().splitlines()
                if line.startswith("Pss:")
            )
        )
        / 1024
    )


def sample(desk, worker, isp):
    if home() != desk:
        raise RuntimeError("foreground changed")
    info = (AX / "isp/info").read_text().splitlines()
    hz = next(float(info[i + 1].split()[0]) for i, x in enumerate(info) if x.startswith("curtFps"))
    maps = (worker / "maps").read_text()
    cmm = int(re.search(r"used=(\d+)KB", (AX / "mem_cmm_info").read_text().splitlines()[-1])[1])
    top = (AX / "npu/top").read_text()
    loads = {
        name: float(rate)
        for name, rate in re.findall(
            r"core:(vnpu_\d+)\s+time:\d+\s+period:\d+\s+utilization:(\d+)%", top
        )
    }
    errors = sum(
        int(x)
        for row in (PROC / "interrupts").read_text().splitlines()
        if "npu_err" in row
        for x in row.split()[1 : 1 + os.cpu_count()]
    )
    metrics = dict(
        hz=hz,
        worker_pss_mib=pss(worker),
        desk_pss_mib=pss(desk),
        cmm_kib=cmm,
        vm_areas=len(maps.splitlines()),
        **loads,
    )
    return (
        metrics,
        [stat(p) for p in (desk, worker, isp)],
        errors,
        all(("/" + x + ".so") in maps for x in ("_ambient_frame", "_ambient_isp")),
    )


def run(seconds, npu):
    desk = home()
    worker = find(desk)
    isp = next(
        t for t in (worker / "task").iterdir() if (t / "comm").read_text().strip() == "ISP_RUN_0"
    )
    switch = AX / "npu/enable"
    mode = switch.read_text().strip()
    if mode not in ("0", "1"):
        raise RuntimeError("unknown statistics mode")
    changed = npu and mode == "0"

    def interrupt(*_):
        raise KeyboardInterrupt

    for sig in [signal.SIGTERM, signal.SIGHUP]:
        signal.signal(sig, interrupt)
    values = []
    try:
        if changed:
            switch.write_text("1\n")
        start = time.monotonic()
        for i in range(seconds + 1):
            time.sleep(max(0, start + i - time.monotonic()))
            row, cur, err, loaded = sample(desk, worker, isp)
            if i == 0:
                first = cur
                before = err
                print("native modules mapped", loaded, flush=True)
            if [v[0] for v in first] != [v[0] for v in cur]:
                raise RuntimeError("process changed")
            if i:
                values.append(row)
        dt = time.monotonic() - start
    finally:
        if changed:
            switch.write_text("0\n")
        if switch.read_text().strip() != mode:
            raise RuntimeError("statistics changed")
    print(
        "steady seconds", round(dt, 2), "NPU error IRQ delta", err - before, "nputop restored", mode
    )
    for label, a, b in zip(("desktop", "companion", "isp"), first, cur):
        print(label, "CPU single core %", round(100 * (b[1] - a[1]) / SCALE / dt, 2))
    for k in sorted(set().union(*(x.keys() for x in values))):
        nums = [x[k] for x in values if k in x]
        print(
            k,
            "n",
            len(nums),
            "min/median/max, end-start",
            *(
                round(x, 2)
                for x in (min(nums), statistics.median(nums), max(nums), nums[-1] - nums[0])
            ),
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument(
        "--npu", action="store_true", help="temporarily enable driver profiling when off"
    )
    args = p.parse_args()
    if not 3 <= args.seconds <= 300:
        p.error("duration 3..300 seconds")
    run(args.seconds, args.npu)
