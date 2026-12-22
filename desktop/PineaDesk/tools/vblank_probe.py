"""Read the MaixCAM2 DSI video output IRQ counter, without opening a device.

Measurements describe display interrupts, not application delivery or light
output. The driver reports its own interval separately. Sampling uncertainty
and scheduling jitter limit the usefulness of these observations for pacing.
"""

import argparse
import json
import os
import re
import signal
import statistics
import time


SOURCE = "/proc/ax_proc/vo/display_status"
# Mode OutInfo ComposeInfo Irqs IrqInterval Refresh(rounded) HTimings ...
ROW = re.compile(rb"\bOFFLINE[ \t]+DSI-\S+[ \t]+\S+[ \t]+(\d+)[ \t]+(\d+)[ \t]+([\d.]+)\(")


def counter(data):
    matches = ROW.findall(data)
    if len(matches) != 1:
        raise ValueError("Expected one active OFFLINE DSI row in display_status")
    count, us, hz = matches[0]
    return int(count), int(us), float(hz)


def p95(values):
    return sorted(values)[(95 * len(values) - 1) // 100]


def analyse(samples):
    # A counter transition must have happened between the start of the last
    # read returning the old value and the end of the first returning the new.
    edges = []
    missed = 0
    for (start, _, prev), (_, end, count) in zip(samples, samples[1:]):
        step = count - prev
        if step < 0:
            raise ValueError("VO counter reset, refusing to combine samples")
        if step:
            missed += step - 1
            edges.append((count, start, end))
    if len(edges) < 12:
        raise ValueError("No continuously advancing VO counter")
    # Fit edge midpoints on their true count, keeping gaps in the sequence.
    base, origin, _ = edges[0]
    x = [n - base for n, _, _ in edges]
    y = [(a - origin + b - origin) / 2 for _, a, b in edges]
    xm = sum(x) / len(x)
    ym = sum(y) / len(y)
    period = sum((i - xm) * (j - ym) for i, j in zip(x, y)) / sum((i - xm) ** 2 for i in x)
    residual = [abs(j - ym - period * (i - xm)) / 1e6 for i, j in zip(x, y)]
    radii = [(b - a) / 2e6 for _, a, b in edges]
    # This range is for the mean rate between the two bracketed transitions.
    # It describes polling precision, not a statistical confidence interval.
    lower_span = edges[-1][1] - edges[0][2]
    upper_span = edges[-1][2] - edges[0][1]
    if lower_span <= 0 or period <= 0:
        raise ValueError("Timing sample too short")

    def hz(n):
        return round(n, 4)

    return dict(
        count_increment=samples[-1][2] - samples[0][2],
        transitions_seen=len(edges),
        unobserved_steps=missed,
        fitted_hz=hz(1e9 / period),
        period_ms=round(period / 1e6, 5),
        mean_hz_range=[hz(x[-1] * 1e9 / upper_span), hz(x[-1] * 1e9 / lower_span)],
        edge_half_window_ms_p95=round(p95(radii), 3),
        fit_residual_ms_p95=round(p95(residual), 3),
        read_us_p95=round(p95([b - a for a, b, _ in samples]) / 1e3, 2),
    )


def sample(fd, seconds, interval_ms):
    ticks = []
    intervals = []
    refresh = None
    now = time.monotonic_ns
    start = now()
    stop = start + round(seconds * 1e9)
    period = round(interval_ms * 1e6)
    cpu = time.process_time_ns()
    while True:
        before = now()
        raw = os.pread(fd, 32768, 0)
        after = now()
        count, interval, hz = counter(raw)
        if refresh is not None and hz != refresh:
            raise ValueError("Display refresh mode changed during sampling")
        refresh = hz
        if ticks and ticks[-1][2] != count:
            intervals.append(interval)
        ticks.append((before, after, count))
        if after >= stop:
            break
        # Skip stale samples after scheduler stalls. Never spin for the next edge.
        t = now()
        due = start + ((t - start) // period + 1) * period
        time.sleep((due - t) / 1e9)
    cpu = time.process_time_ns() - cpu
    span = ticks[-1][1] - start
    rates = analyse(ticks)
    return dict(
        seconds=round(span / 1e9, 3),
        samples=len(ticks),
        one_core_pct=round(100 * cpu / span, 2),
        driver_refresh_hz=refresh,
        driver_irq_interval_us_p50=statistics.median(intervals),
        driver_irq_interval_us_p95=p95(intervals),
        **rates,
    )


def expired(*args):
    raise TimeoutError("VO sample deadline exceeded")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--poll-ms", type=float, default=4)
    opts = parser.parse_args()
    if not (1 <= opts.seconds <= 12 and 2 <= opts.poll_ms <= 12):
        parser.error("seconds must be 1..12 and poll-ms must be 2..12")
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, opts.seconds + 1)
    try:
        fd = os.open(SOURCE, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            result = sample(fd, opts.seconds, opts.poll_ms)
        finally:
            os.close(fd)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps(dict(source=SOURCE, **result), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
