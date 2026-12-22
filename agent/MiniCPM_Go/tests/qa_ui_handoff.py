"""Check Rust conversation and foreground handoff with a fake desktop on Linux.

The test only launches --demo. All frames, inputs, jobs and camera claims are
synthetic. No screenshots are written and no real application is launched.
"""

import argparse
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import time


RGB = 640 * 480 * 3
ZERO = struct.pack("!HHB", 0, 0, 0)


def check(link, frame):
    def packet(reply, expected):
        if reply is not None:
            link.send(reply)
        actual = link.recv(64)
        assert actual in expected, (actual[:1], expected)
        return actual

    def settle():
        # Enter with J awaiting its reply or after acknowledging B. Return
        # at a new J only after the asynchronous snapshot has replaced frames.
        deadline = time.monotonic() + 3
        last = time.monotonic()
        updated = False
        while time.monotonic() < deadline:
            op = packet(None, (b"J", b"R"))
            if op == b"R":
                last = time.monotonic()
                updated = True
                link.send(b"K")
            elif updated and time.monotonic() - last > 0.16:
                data = os.pread(frame, RGB, 0)
                assert len(data) == RGB and any(data)
                return hashlib.sha256(data).digest()
            else:
                time.sleep(0.006)
                link.send(ZERO)
        raise TimeoutError("no settled Rust frame")

    def tap(x, y, end=None):
        packet(struct.pack("!HHB", x, y, 1), (b"T",))
        if end:
            packet(struct.pack("!HHB", *end, 1), (b"T",))
            x, y = end
        link.send(struct.pack("!HHB", x, y, 0))
        return settle()

    def decline():
        packet(b"P", (b"F",))
        packet(b"K", (b"J",))

    packet(None, (b"I",))
    packet(b"K", (b"B",))
    link.send(b"0")
    home = settle()
    keyboard = tap(150, 432)
    assert keyboard != home
    decline()
    # Compose 我, then return to chat without submitting the draft.
    for x, y in [(50, 431), (103, 226), (540, 226), (282, 431)]:
        tap(x, y)
    drafted = tap(4, 240, (103, 240))
    assert drafted not in (home, keyboard)
    packet(b"P", (b"P",))
    assert os.pread(frame, RGB, 0) == bytes(RGB), "old conversation exposed while parked"
    packet(b"K", (b"B",))
    link.send(b"0")
    assert settle() == drafted, "draft changed during foreground handoff"
    assert tap(546, 431) == home, "sending left the chat"
    assert tap(132, 344) not in (home, keyboard, drafted)
    decline()
    assert tap(593, 110) == home, "closing progress did not return to chat"
    packet(struct.pack("!HHB", 601, 34, 1), (b"T",))
    packet(struct.pack("!HHB", 601, 34, 0), (b"H",))
    packet(b"K", (b"E",))


def main():
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("build/ui53/go-ui53"))
    binary = parser.parse_args().binary.resolve(strict=True)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    fd = os.memfd_create("ui63-demo")
    try:
        os.ftruncate(fd, 640 * 480 * 4)
        with (
            a,
            b,
            subprocess.Popen(
                [binary, str(fd), str(b.fileno()), "--demo"],
                cwd=binary.parent,
                stdin=subprocess.DEVNULL,
                pass_fds=(fd, b.fileno()),
                env=dict(os.environ, GO54_NO_CAPTURE="1"),
            ) as proc,
        ):
            b.close()
            a.settimeout(5)
            try:
                check(a, fd)
                assert proc.wait(timeout=3) == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
        print(
            "PASS chat send, editor refusal, park, frame wipe, draft restore, progress and return"
        )
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
