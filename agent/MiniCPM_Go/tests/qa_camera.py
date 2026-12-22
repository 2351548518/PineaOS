"""Opt-in local hardware verification. No files, thumbnails, model calls or media logging.

After installation run /usr/local/bin/python3 -IB tests/qa_camera.py --preview
for a local preview only. Use --shutter instead only with permission for one
in-memory JPEG. The test requires an idle, unoccupied camera on the home screen.
"""

import argparse
import base64
import os
from pathlib import Path
import resource
import socket
import struct
import subprocess
import time

APP = Path("/maixapp/apps/minicpm_go")
BUSY = Path("/maixapp/modelbest/run/busy")
STATE = Path("/run/pineadesk/state")
PENDING = Path("/run/pineadesk/go-handoff")
TALK = Path("/var/lib/minicpm-go-ui/talk.json")
HEADER = struct.Struct("!cI")


def packet(channel):
    def receive(size):
        data = bytearray()
        while len(data) < size:
            block = channel.recv(size - len(data))
            if not block:
                raise RuntimeError("viewfinder closed early")
            data.extend(block)
        return data

    kind, value = HEADER.unpack(receive(5))
    if kind == b"E":
        raise RuntimeError(f"capture error {value}")
    if kind == b"F":
        receive(320 * 240 * 3)
        return kind, value
    assert kind == b"J" and 8 <= value <= 1048576
    jpeg = base64.b64decode(receive(value), validate=True)
    assert jpeg.startswith(b"\xff\xd8\xff") and jpeg.endswith(b"\xff\xd9")
    return kind, len(jpeg)


def check(shutter):
    assert __debug__ and os.geteuid() == 0
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    home = STATE.read_text()
    assert home.strip().endswith(" home")
    assert not any(os.path.lexists(p) for p in (PENDING, BUSY, TALK))

    def guard():
        assert STATE.read_text() == home and not any(os.path.lexists(p) for p in (PENDING, TALK))

    link, child = socket.socketpair()
    with child, link:
        link.settimeout(14)
        t = time.monotonic()
        with subprocess.Popen(
            ["/usr/local/bin/python3", "-IBu", "bridge54.py", "--viewfinder"],
            stdin=child,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=APP,
        ) as proc:
            child.close()
            try:
                for index in range(1, 13):
                    guard()
                    link.sendall(b"N")
                    assert packet(link) == (b"F", index)
                    if index == 1:
                        first = time.monotonic()
                        assert BUSY.read_text().strip() == str(proc.pid)
                last = time.monotonic()
                print(
                    "live frames",
                    index,
                    "first_ms",
                    round((first - t) * 1000),
                    "steady_fps",
                    round((index - 1) / (last - first), 1),
                    flush=True,
                )
                if shutter:
                    guard()
                    link.sendall(b"N" + HEADER.pack(b"P", index))
                    assert packet(link) == (b"F", index + 1)
                    kind, size = packet(link)
                    assert kind == b"J" and size > 100
                    print(
                        "JPEG valid in memory, shutter incl. release_ms",
                        round((time.monotonic() - last) * 1000),
                    )
            finally:
                link.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=8)
            assert proc.returncode == 0
    guard()
    assert not os.path.lexists(BUSY)
    print("PASS camera lease released, no upload or photo write")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--shutter", action="store_true")
    check(cli.parse_args().shutter)
