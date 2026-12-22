"""Offline Linux scheduling A/B. No screen, input, apps or system settings.

Run as a standalone single-threaded process with python3 -I -B. Each simulated
warm-up iteration decompresses synthetic bytes, hashes them and parses JSON.
Misses are synthetic 59.27 Hz deadlines, not observed panel scanouts.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time
import zlib


HZ = 59.27
PERIOD = round(1_000_000_000 / HZ)
# Pin the parent only after fork so that main1 leaves the child unpinned.
CASES = ("idle", "default", "bg_nice8", "main1_bg0", "main1")


def synthetic_frame(native):
    sys.path.insert(0, str(Path(native).resolve()))
    try:
        import native_blit
    finally:
        sys.path.pop(0)
    if not native_blit.available():
        raise RuntimeError("native blit library unavailable")
    page = bytes(range(256)) * 3600
    draw = native_blit.prepare_paging(page, page[::-1], 1)
    for p in (0.16, 0.47, 0.72, 0.92):
        if len(draw(p)) != 640 * 480 * 3:
            raise RuntimeError("unexpected RGB frame size")
    return draw


def worker(peer, case, slots):
    """The child sets its own normal scheduling parameters and expires independently."""
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(2)
    if case == "bg_nice8":
        os.nice(8)
    if case == "main1_bg0":
        os.sched_setaffinity(0, {0})
    packed = zlib.compress(bytes(range(256)) * 128)
    manifest = json.dumps([{"tile": i, "label": "demo"} for i in range(40)])

    def unit():
        hashlib.sha256(zlib.decompress(packed)).digest()
        json.loads(manifest)

    unit()
    peer.sendall(b"ready")
    start = int(peer.recv(32))
    stop = start + slots * PERIOD
    while time.monotonic_ns() < start:
        unit()
    count = 0
    while time.monotonic_ns() < stop:
        unit()
        count += 1
    peer.sendall(str(count).encode("ascii"))


def measure(draw, start, slots, clock=time.monotonic_ns, sleep=time.sleep):
    """Sample absolute frame starts. Skip stale slots instead of drawing in bursts."""
    wake, compute = [], []
    missed = slot = 0
    while slot < slots:
        target = start + slot * PERIOD
        remaining = target - clock()
        if remaining > 0:
            sleep(remaining / 1e9)
        before = clock()
        draw((slot % 12 + 0.5) / 12)  # Never take the endpoint fast path.
        after = clock()
        wake.append(max(0, before - target))
        compute.append(after - before)
        lost = max(0, (after - target) // PERIOD)
        missed += min(slots - slot, lost)
        slot += 1 + lost
    return wake, compute, missed


def trial(case, draw, slots):
    if case == "idle":
        start = time.monotonic_ns() + 30_000_000
        return (*measure(draw, start, slots), 0)

    original = os.sched_getaffinity(0)
    pin = case in ("main1", "main1_bg0")
    host, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with host, peer:
        pid = os.fork()
        if pid == 0:
            try:
                host.close()
                worker(peer, case, slots)
            except BaseException:
                os._exit(1)
            os._exit(0)
        try:
            peer.close()
            host.settimeout(2)
            if host.recv(16) != b"ready":
                raise RuntimeError("background setup failed")
            if pin:
                os.sched_setaffinity(0, {1})
            start = time.monotonic_ns() + 30_000_000
            host.sendall(str(start).encode("ascii"))
            results = measure(draw, start, slots)
            count = int(host.recv(32))
            return (*results, count)
        finally:
            # Never adjust a foreign PID. Closing the peer also wakes a child
            # that has not yet received its start time.
            try:
                host.close()
            finally:
                try:
                    if pin:
                        os.sched_setaffinity(0, original)
                finally:
                    os.waitpid(pid, 0)


def summarize(trials, slots):
    wake = [v for w, _, _, _ in trials for v in w]
    compute = [v for _, c, _, _ in trials for v in c]

    def ms(samples, pct):
        return round(sorted(samples)[(len(samples) * pct - 1) // 100] / 1e6, 3)

    return {
        "frames": len(wake),
        "wake_p50_ms": ms(wake, 50),
        "wake_p95_ms": ms(wake, 95),
        "wake_max_ms": ms(wake, 100),
        "draw_p50_ms": ms(compute, 50),
        "draw_p95_ms": ms(compute, 95),
        "total_p95_ms": ms([a + b for a, b in zip(wake, compute)], 95),
        "missed": sum(t[2] for t in trials),
        "bg_ops_s": round(sum(t[3] for t in trials) * 1e9 / (slots * PERIOD * len(trials))),
    }


def run(native, quick=False):
    deadline = time.monotonic() + 17
    if not sys.platform.startswith("linux") or os.sched_getaffinity(0) != {0, 1}:
        raise RuntimeError("requires Linux with CPUs 0 and 1 available")
    draw = synthetic_frame(native)
    slots = 32 if quick else 64
    rows = {case: [] for case in CASES}
    for case in CASES if quick else CASES + CASES[::-1]:
        if time.monotonic() >= deadline:
            raise TimeoutError("benchmark time budget exhausted")
        rows[case].append(trial(case, draw, slots))
    rounds = 1 if quick else 2
    return {
        "hz": HZ,
        "rounds": rounds,
        "slots_per_case": slots * rounds,
        "cases": {k: summarize(v, slots) for k, v in rows.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", type=Path, default=Path(__file__).resolve().parents[1] / "native"
    )
    parser.add_argument("--quick", action="store_true", help="one 32-slot pass per case")
    args = parser.parse_args()

    def expired(*_):
        raise TimeoutError("benchmark timeout")

    linux = sys.platform.startswith("linux")
    if linux:
        previous = signal.signal(signal.SIGALRM, expired)
        signal.alarm(19)
    try:
        result = run(args.native, args.quick)
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    finally:
        if linux:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
