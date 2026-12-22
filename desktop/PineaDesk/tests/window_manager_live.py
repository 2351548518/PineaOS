"""Read-only check after returning to the PineaDesk home screen.

python3 -IBu tests/window_manager_live.py
python3 -IBu tests/window_manager_live.py --require-replay

Reads only /run/pineadesk/state and /run/pineadesk/wm26. Counts are cumulative
for one renderer. A replay decision alone is not proof of a panel scanout.
"""

import argparse
import json
import os
import stat
import struct
import sys
import time
from typing import NamedTuple


class Report(NamedTuple):
    version: int
    pid: int
    seq: int
    heartbeat_ms: int
    bindings: int
    direct: int
    hidden: int
    replays: int
    rejected: int
    rows: int
    owner: int


ABI = struct.Struct("<11Q")


def read(directory, name, size):
    fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        meta = os.fstat(fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid or meta.st_mode & 0o022:
            raise ValueError("unexpected file owner, mode or type")
        return os.read(fd, size + 1)
    finally:
        os.close(fd)


def sample(directory):
    before = read(directory, "state", 64)
    state = before.split()
    if len(state) != 2 or not state[0].isdigit() or state[1] != b"home":
        raise ValueError("home not active")
    first = read(directory, "wm26", ABI.size)
    if len(first) != ABI.size or first != read(directory, "wm26", ABI.size):
        raise ValueError("unstable or incomplete report")
    if read(directory, "state", 64) != before:
        raise ValueError("foreground changed")
    s = Report(*ABI.unpack(first))
    if s.version != 26 or s.pid <= 1 or s.pid != int(state[0]):
        raise ValueError("version or renderer PID mismatch")
    if s.seq < 2 or s.seq % 2:
        raise ValueError("uncommitted report")
    if not s.bindings or not s.direct or s.owner != 0 or s.rows != 0:
        raise ValueError("window state does not match the visible desktop")
    # The writer uses CLOCK_MONOTONIC_COARSE, not the wall clock.
    age = time.monotonic_ns() // 1_000_000 - s.heartbeat_ms
    if not -25 <= age <= 1500:
        raise ValueError("stale or invalid heartbeat")
    return s


def check(directory, require_replay):
    start = last = None
    updates = 0
    reason = "no heartbeat"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            current = sample(directory)
        except (ValueError, FileNotFoundError) as exc:
            reason = str(exc)
        else:
            if last is None:
                start = last = current
            elif current != last:
                if current.pid != last.pid:
                    raise ValueError("renderer restarted during observation")
                if current.seq <= last.seq or current.heartbeat_ms <= last.heartbeat_ms:
                    raise ValueError("sequence or heartbeat did not advance together")
                if any(new < old for old, new in zip(last[4:9], current[4:9])):
                    raise ValueError("native counters moved backwards")
                updates += 1
                last = current
            if updates >= 3:
                if require_replay and (not last.hidden or not last.replays):
                    raise ValueError("no hidden frames or replay decisions in this renderer")
                return dict(
                    last._asdict(),
                    start_seq=start.seq,
                    updates=updates,
                    elapsed_ms=last.heartbeat_ms - start.heartbeat_ms,
                    state="home",
                )
            reason = "heartbeat or sequence did not advance three times"
        time.sleep(0.045)
    raise ValueError(reason)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--require-replay", action="store_true")
    args = cli.parse_args()
    if sys.platform != "linux" or os.geteuid() != 0:
        cli.error("run on the paired board as root")
    try:
        fd = os.open("/run/pineadesk", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
        try:
            meta = os.fstat(fd)
            if meta.st_uid or meta.st_mode & 0o077:
                raise ValueError("unexpected renderer directory owner or mode")
            result = check(fd, args.require_replay)
        finally:
            os.close(fd)
    except (OSError, ValueError) as exc:
        raise SystemExit("FAIL WM26 " + str(exc))
    print("PASS WM26", json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
