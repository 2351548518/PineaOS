"""Exercise the v55 Rust UI with synthetic touches and its built-in demo data.

No live mode. No real device media, application launch or model requests.
--frames may point to an existing output folder; only named test PNGs are
replaced. All route assertions run with or without frame export.
"""

import argparse
from collections import deque
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time
import zlib


SIZE = 640 * 480 * 3
BACK = ((4, 240, 1), (105, 245, 1), (0, 0, 0))


def tap(x, y):
    return ((x, y, 1), (x, y, 0))


# Each step describes the resulting frame. The optional third column requires
# the exact screen we came from, not merely a different framebuffer.
STEPS = (
    ("badge", tap(293, 34)),
    ("pet-settings", tap(493, 32)),
    ("pet-theme", tap(482, 206)),
    ("pet-cancel", BACK, "pet-settings"),
    ("pet-size", tap(479, 280)),
    ("pet-dismiss", tap(282, 109), "pet-settings"),
    ("pet-question", tap(563, 428)),
    ("pet-editor-close", BACK, "pet-settings"),
    ("pet-exclusive", tap(275, 358)),
    ("pet-exclusive-cancel", tap(133, 432), "pet-settings"),
    ("pet-parent", BACK, "badge"),
    ("pet-change", tap(573, 116)),
    ("pet-home-updated", tap(596, 33)),
    ("pet-reopen", tap(301, 39), "pet-change"),
    ("pet-reset", tap(470, 109), "badge"),
    ("pet-again", tap(491, 29), "pet-settings"),
    ("pet-chat", tap(539, 34), "home"),
    ("sessions", tap(37, 35)),
    ("home2", BACK, "home"),
    ("tasks", tap(451, 30)),
    ("job", tap(220, 120)),
    ("log", tap(100, 430)),
    ("job2", BACK, "job"),
    ("tasks2", BACK, "tasks"),
    ("home3", BACK, "home"),
    ("keyboard", tap(150, 432)),
    # 9-key 96 and 26-key wo must commit the same Chinese character.
    ("pinyin", tap(398, 361)),
    ("delete", tap(554, 361), "keyboard"),
    ("nine9", tap(398, 361), "pinyin"),
    ("nine96", tap(398, 294)),
    ("word9", tap(282, 431)),
    ("word26", tap(50, 431)),
    ("alphabet", tap(554, 361)),
    ("letter-w", tap(103, 226)),
    ("letters-wo", tap(540, 226)),
    ("word26-again", tap(282, 431), "word26"),
    ("alphabet-again", tap(554, 361), "alphabet"),
    ("english", tap(145, 431)),
    ("symbols", tap(419, 431)),
    ("digit", tap(103, 226)),
    ("symbols-again", tap(554, 361), "symbols"),
    ("english-again", tap(145, 431), "english"),
    ("type", tap(67, 291)),
    ("cursor", tap(42, 110)),
    ("insert", tap(103, 226)),
    ("erase", tap(540, 350), "cursor"),
    ("cursor-end", tap(598, 110), "type"),
    # v63 accepts the message in place. The fixed demo timeline is identical
    # after the round trip. Inspect steps explicitly and dismiss, with no jump.
    ("chat", tap(539, 432), "home"),
    ("process", tap(160, 344)),
    ("process-close", tap(593, 110), "home"),
    ("voice", tap(508, 430)),
    ("muted", tap(85, 430)),
    ("home4", BACK, "home"),
    ("attachments", tap(44, 430)),
    ("gallery", tap(110, 156)),
    ("attached", tap(118, 118)),
    ("ask-image", tap(160, 430)),
    ("attached2", BACK, "attached"),
    ("removed", tap(585, 341), "home"),
    ("tools", tap(520, 34)),
    ("pets", tap(113, 409)),
    ("baby", tap(577, 104)),
    ("flowers", tap(289, 236)),
    ("salary", tap(469, 110)),
    ("tools-pet", BACK, "tools"),
    ("camera", tap(115, 190)),
    ("camera-deep", tap(421, 181)),
    ("frozen", tap(160, 424)),
    ("question", tap(271, 424)),
    ("frozen2", BACK, "frozen"),
    ("retake", tap(96, 424), "camera-deep"),
    ("tools2", BACK, "tools"),
    ("terminal", tap(320, 290)),
    ("tools3", BACK, "tools"),
    ("files", tap(115, 290)),
    ("edit", tap(130, 198)),
    # Modify the fixture's '210' to '21'; cancellation must keep this edit.
    ("modified", tap(540, 350)),
    ("approve", tap(519, 437)),
    ("retry", tap(65, 425), "modified"),
    ("files2", BACK, "files"),
    ("tools4", BACK, "tools"),
    ("workspace", tap(310, 105)),
    ("extensions", tap(512, 105)),
    ("tools5", tap(115, 105), "tools"),
    ("ai", tap(515, 290)),
    ("tools6", BACK, "tools"),
    ("consent", tap(320, 190)),
    ("tools7", tap(113, 431), "tools"),
    ("home5", BACK, "home"),
    ("exit", tap(601, 34)),
)


def write_png(path, data):
    def chunk(kind, raw):
        return struct.pack(">I", len(raw)) + kind + raw + struct.pack(">I", zlib.crc32(kind + raw))

    rows = b"".join(b"\0" + data[i : i + 1920] for i in range(0, len(data), 1920))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
        try:
            fp.write(
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">2I5B", 640, 480, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows, 2))
                + chunk(b"IEND", b"")
            )
            fp.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def check(args, frame, link, child):
    binary = args.binary.resolve(strict=True)
    cmd = [binary, str(frame), str(child.fileno()), "--demo"]
    begin = time.monotonic()
    with subprocess.Popen(
        cmd,
        cwd=binary.parent,
        pass_fds=(frame, child.fileno()),
        env=dict(os.environ, GO54_NO_CAPTURE="1"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        child.close()
        link.settimeout(5)
        batch = deque()
        pages = {}
        frames = rss = 0
        last = begin
        pending = True
        current = "home"
        expected = None
        first = None
        steps = iter(STEPS)
        previous = None
        exited = False
        try:
            while time.monotonic() - begin < 38:
                op = link.recv(512)
                if op == b"I":
                    response = b"K"
                elif op == b"B":
                    response = b"0"
                elif op == b"R":
                    frames += 1
                    last = time.monotonic()
                    if first is None:
                        first = last - begin
                    pending = False
                    response = b"K"
                elif op in (b"J", b"T"):
                    if (
                        not batch
                        and not pending
                        and frames >= 2
                        and time.monotonic() - last > 0.115
                    ):
                        root = Path("/proc", str(proc.pid))
                        assert (root / "exe").resolve() == binary, current
                        maps = (root / "maps").read_text()
                        assert "libpython" not in maps and "_imaging." not in maps, current
                        assert "libfreetype" in maps and "libcjson" in maps, current
                        for task in (root / "task").iterdir():
                            try:
                                assert not (task / "children").read_bytes().strip(), current
                            except FileNotFoundError:
                                pass
                        rss = max(
                            rss, int((root / "status").read_text().split("VmRSS:")[1].split()[0])
                        )
                        raw = os.pread(frame, SIZE, 0)
                        assert len(raw) == SIZE
                        digest = hashlib.sha256(raw).digest()
                        if args.frames:
                            write_png(args.frames / (current + ".png"), raw)
                        assert digest != previous, ("unchanged frame", current)
                        if expected is not None:
                            assert digest == pages[expected], (
                                "wrong back destination",
                                current,
                                expected,
                            )
                        pages[current] = previous = digest
                        current, touches, *reference = next(steps)
                        expected = reference[0] if reference else None
                        batch.extend(touches)
                        pending = True
                        last = time.monotonic()
                    if not batch and time.monotonic() - last > 4:
                        raise AssertionError(("no stable frame", current, frames))
                    time.sleep(0.008)
                    response = struct.pack("!HHB", *(batch.popleft() if batch else (0, 0, 0)))
                elif op == b"H":
                    assert current == "exit"
                    exited = True
                    response = b"K"
                elif op == b"E":
                    break
                else:
                    raise AssertionError(
                        ("unexpected operation", op[:30], frames, current, proc.poll())
                    )
                link.send(response)
            else:
                raise AssertionError(("timeout", current, frames))
            assert proc.wait(2) == 0 and exited
            assert current == "exit" and len(pages) == len(STEPS) and rss
            for group in (
                ("home", "sessions", "tasks", "job", "log"),
                ("tools", "workspace", "extensions", "camera", "terminal", "files", "consent"),
                ("edit", "modified", "approve"),
                ("ai", "keyboard", "alphabet", "english", "symbols"),
                ("keyboard", "nine9", "nine96", "word9"),
                ("alphabet", "letter-w", "letters-wo", "word26"),
            ):
                assert len({pages[name] for name in group}) == len(group), (
                    "duplicate pages",
                    group,
                )
            checks = (
                "home",
                "pet-home-updated",
                "badge",
                "pet-settings",
                "pet-theme",
                "pet-size",
                "pet-exclusive",
                "pet-question",
            )
            assert len({pages[name] for name in checks}) == len(checks)
            print(
                "PASS synthetic",
                len(pages),
                "screens",
                len(set(pages.values())),
                "distinct",
                frames,
                "frames",
                "first_ms",
                round(first * 1000, 1),
                "rss_KiB",
                rss,
                flush=True,
            )
        finally:
            if proc.poll() is None:
                proc.kill()


def main():
    if not __debug__:
        raise SystemExit("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("build/ui53/go-ui53"))
    parser.add_argument("--frames", type=Path)
    args = parser.parse_args()
    if args.frames:
        args.frames.mkdir(mode=0o700, parents=True, exist_ok=True)
        assert args.frames.is_dir() and not args.frames.is_symlink()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    fd = os.memfd_create("ui55-test")
    try:
        os.ftruncate(fd, 640 * 480 * 4)
        with a, b:
            check(args, fd, a, b)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
