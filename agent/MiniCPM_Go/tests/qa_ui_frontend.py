"""Exercise go-ui53 via a synthetic PineaDesk socket, without a real display.

Default: fake events and fake task service. --frames DIR saves only synthetic
screens. --live-read checks the installed UI's first two frames, with no taps,
no captures, no task submission, no model traffic and no application switch.
"""

import argparse
from collections import deque
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import time
import zlib

APP = Path("/maixapp/apps/minicpm_go")
SIZE = 640 * 480 * 3


def write_png(path, data):
    def chunk(kind, raw):
        return struct.pack(">I", len(raw)) + kind + raw + struct.pack(">I", zlib.crc32(kind + raw))

    rows = b"".join(b"\0" + data[i : i + 1920] for i in range(0, len(data), 1920))
    with path.open("xb") as fp:
        fp.write(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">2I5B", 640, 480, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 2))
            + chunk(b"IEND", b"")
        )


def check(args, frame, link, child):
    binary = args.binary.resolve()
    cmd = [binary, str(frame), str(child.fileno())]
    if not args.live_read:
        cmd.append("--demo")
    begin = time.monotonic()
    with subprocess.Popen(
        cmd,
        cwd=APP if args.live_read else binary.parent,
        pass_fds=(frame, child.fileno()),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        child.close()
        link.settimeout(4)
        batch = deque()
        seen = []
        frames = 0
        last = begin
        pending = True
        current = ""
        first = None
        rss = 0

        def tap(x, y):
            batch.extend([(x, y, 1), (0, 0, 0)])

        def back():
            batch.extend([(4, 240, 1), (105, 245, 1), (0, 0, 0)])

        steps = iter(
            [
                ("drawer", lambda: tap(38, 36)),
                ("home2", back),
                ("tasks", lambda: tap(452, 34)),
                ("job", lambda: tap(257, 105)),
                ("log", lambda: tap(109, 438)),
                ("job2", back),
                ("tasks2", back),
                ("home3", back),
                ("keyboard", lambda: tap(150, 432)),
                ("pinyin", lambda: tap(103, 226)),
                ("delete", lambda: tap(540, 350)),
                ("english", lambda: tap(47, 433)),
                ("type", lambda: tap(67, 291)),
                ("receipt", lambda: tap(539, 432)),
                ("chat", lambda: tap(557, 36)),
                ("voice", lambda: tap(518, 430)),
                ("muted", lambda: tap(85, 431)),
                ("home4", back),
                ("tools", lambda: tap(44, 430)),
                ("camera", lambda: tap(503, 122)),
                ("tools2", back),
                ("terminal", lambda: tap(130, 198)),
                ("tools3", back),
                ("files", lambda: tap(139, 114)),
                ("edit", lambda: tap(134, 198)),
                ("approve", lambda: tap(519, 437)),
                ("files2", lambda: tap(65, 425)),
                ("tools4", back),
                ("tools5", lambda: tap(552, 430)),
                ("tools6", lambda: tap(552, 430)),
                ("tools7", lambda: tap(552, 430)),
                ("consent", lambda: tap(127, 194)),
                ("tools8", lambda: tap(113, 431)),
                ("home5", lambda: tap(551, 35)),
                ("drawer2", lambda: tap(37, 35)),
                ("ai", lambda: tap(128, 346)),
                ("drawer3", back),
                ("background", lambda: tap(447, 212)),
                ("home6", lambda: tap(542, 36)),
                ("exit", lambda: tap(565, 34)),
            ]
        )
        try:
            while time.monotonic() - begin < 32:
                op = link.recv(512)
                if op == b"I":
                    response = b"K"
                elif op == b"B":
                    response = b"0"
                elif op == b"R":
                    frames += 1
                    first = first if first is not None else time.monotonic() - begin
                    last = time.monotonic()
                    pending = False
                    response = b"K"
                elif op in (b"J", b"T"):
                    if not batch and not pending and frames >= 2 and time.monotonic() - last > 0.11:
                        maps = Path(f"/proc/{proc.pid}/maps").read_text()
                        assert "libpython" not in maps and "_imaging." not in maps
                        assert "libfreetype" in maps and "libcjson" in maps
                        rss = max(
                            rss,
                            int(
                                Path(f"/proc/{proc.pid}/status")
                                .read_text()
                                .split("VmRSS:")[1]
                                .split()[0]
                            ),
                        )
                        if args.live_read:
                            link.send(b"X")
                            continue
                        raw = os.pread(frame, SIZE, 0)
                        assert len(raw) == SIZE
                        digest = hashlib.sha256(raw).digest()
                        if seen and digest == seen[-1][1]:
                            raise AssertionError("Unchanged synthetic frame at " + current)
                        seen.append((current or "home", digest))
                        if args.frames:
                            write_png(args.frames / ((current or "home") + ".png"), raw)
                        current, step = next(steps)
                        step()
                        pending = True
                    time.sleep(0.008)
                    response = struct.pack("!HHB", *(batch.popleft() if batch else (0, 0, 0)))
                elif op == b"H":
                    assert current == "exit"
                    response = b"K"
                elif op == b"E":
                    break
                else:
                    raise AssertionError(
                        ("Unexpected operation", op[:30], frames, current, proc.poll())
                    )
                link.send(response)
            else:
                raise AssertionError(("Timeout", current, frames))
            print("pages", len(seen), "distinct", len(set(v for _, v in seen)), flush=True)
            assert proc.wait(2) == 0
            assert frames >= 2 and rss
            if not args.live_read:
                assert current == "exit" and len(seen) == 40 and len(set(v for _, v in seen)) >= 22
            print(
                "PASS",
                "live-read" if args.live_read else "synthetic",
                len(seen),
                "screens",
                frames,
                "frames",
                "first_ms",
                round(first * 1000, 1),
                "rss_KiB",
                rss,
            )
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, default=Path("build/ui53/go-ui53"))
    g = p.add_mutually_exclusive_group()
    g.add_argument("--frames", type=Path)
    g.add_argument("--live-read", action="store_true")
    args = p.parse_args()
    if args.frames:
        args.frames.mkdir(mode=0o700)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    fd = os.memfd_create("ui53-test")
    try:
        os.ftruncate(fd, 640 * 480 * 4)
        with a, b:
            check(args, fd, a, b)
    finally:
        os.close(fd)
