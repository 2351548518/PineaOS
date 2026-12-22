"""Read-only scanout diagnostics. No Maix import, display access or camera access."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import statistics
import time


def synthetic():
    """Isolate one CPU buffer clear, not the real TDP/VO path or frame latency."""
    size = 640 * 480 * 3
    buffers = [(ctypes.c_uint8 * size)() for _ in range(3)]
    addresses = [ctypes.addressof(x) for x in buffers]
    for p in addresses:
        ctypes.memset(p, 0xA5, size)
    samples = []
    for i in range(99):
        p = addresses[i % len(addresses)]
        start = time.perf_counter_ns()
        ctypes.memset(p, 0, size)
        elapsed = time.perf_counter_ns() - start
        if i >= 3:
            samples.append(elapsed / 1000)
    if any(bytes(buf) != bytes(size) for buf in buffers):
        raise RuntimeError("synthetic clear mismatch")
    return dict(
        mode="ordinary RAM clear only, no TDP or display",
        machine=platform.machine(),
        samples=len(samples),
        payload_bytes=size,
        clear_wall_us_median=round(statistics.median(samples), 2),
        clear_wall_us_p95=round(sorted(samples)[91], 2),
    )


def counts(text):
    """IRQ lines have one count per CPU followed by controller and device."""
    header, *lines = text.splitlines() or [""]
    n = len(re.findall(r"\bCPU\d+\b", header))
    totals = {}
    if n:
        for line in lines:
            key, _, tail = line.partition(":")
            values = tail.split()
            if len(values) <= n or not all(x.isdecimal() for x in values[:n]):
                continue
            device = " ".join(values[n:]).lower()
            token = re.search(r"tdp|vpp|ivps|dpu|dsi|isp|npu|\bvo\b|ax[_-]?vo", device)
            if token:
                totals[key.strip() + "-" + token[0]] = sum(map(int, values[:n]))
    return totals


def snapshot(pid):
    # Only counters. No argv, command line, frame data or process memory.
    proc = Path("/proc") / str(pid)
    fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    irqs = counts(Path("/proc/interrupts").read_text())
    return (
        time.monotonic(),
        int(fields[19]),
        int(fields[11]) + int(fields[12]),
        int(fields[21]) * os.sysconf("SC_PAGE_SIZE") // 1024,
        irqs,
    )


def observe(pid, seconds):
    a, generation, ticks, rss, first = snapshot(pid)
    time.sleep(seconds)
    b, now, endticks, endrss, last = snapshot(pid)
    if generation != now or ticks > endticks:
        raise RuntimeError("process changed during sample")
    elapsed = b - a
    delta = {k: last[k] - v for k, v in first.items() if k in last and last[k] >= v}
    return dict(
        mode="passive, system-wide IRQ deltas",
        pid=pid,
        wall_s=round(elapsed, 3),
        cpu_one_core_pct=round((endticks - ticks) * 100 / os.sysconf("SC_CLK_TCK") / elapsed, 2),
        rss_start_kib=rss,
        rss_end_kib=endrss,
        irq_delta=delta or None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true", help="measure a local RAM clear")
    mode.add_argument("--pid", type=int, help="passively observe an existing frontend on Linux")
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args()
    if args.pid is not None and (args.pid <= 0 or not 0.5 <= args.seconds <= 300):
        parser.error("positive PID and 0.5 to 300 seconds required")
    print(
        json.dumps(
            synthetic() if args.synthetic else observe(args.pid, args.seconds), sort_keys=True
        )
    )
