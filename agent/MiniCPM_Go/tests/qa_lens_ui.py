"""Opt-in real preview, one manual shutter, retake, back. Never exports a frame.
Run only after the user has approved this local camera check, at an idle desktop.
"""

from collections import deque
import os
from pathlib import Path
import resource
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests"), "/maixapp/apps/pinea_desk"]
import release_service_isolation as guard
import session

try:
    from qa57_launch import controls, pixel, MINT, BG, CARD, TINT, BUSY, TALK, PENDING
except ModuleNotFoundError:
    from qa_navigation_launch import controls, pixel, MINT, BG, CARD, TINT, BUSY, TALK, PENDING


class Touch:
    def __init__(self):
        self.events = deque()
        self.page = None

    def read(self):
        return self.events.popleft() if self.events else (0, 0, False)

    def read_idle(self):
        if not self.events:
            time.sleep(0.013)
        return self.read()

    def available(self, ms=0):
        return bool(self.events)

    def display(self, op, buf):
        assert op == b"R" and len(buf) == 640 * 480 * 3
        # All sampled coordinates lie outside the 320x240 camera rectangle.
        if pixel(buf, 401, 416) == MINT and pixel(buf, 224, 420) == TINT:
            self.page = "captured"
        elif (
            pixel(buf, 78, 421) == MINT
            and pixel(buf, 380, 106) == TINT
            and pixel(buf, 373, 407) == BG
        ):
            self.page = "live"
        else:
            self.page = controls(buf)

    def tap(self, prior, x, y):
        assert self.page == prior and not self.events
        self.events.extend(((x, y, True), (x, y, False)))

    def wait(self, s, home, target, count=1):
        begin = time.monotonic()
        first = 0
        frames = 0
        while time.monotonic() - begin < 15:
            assert (
                guard.BOARD.read_text().strip() == home
                and not TALK.exists()
                and not PENDING.exists()
            )
            before = s.frames
            assert s.step(self.display, self, 0.05)
            if s.frames == before or self.events or self.page != target:
                continue
            frames += 1
            if not first:
                first = time.monotonic()
            if frames >= count:
                print(
                    target,
                    'frames',
                    frames,
                    'first_ms',
                    round((first - begin) * 1000),
                    'fps',
                    round((frames - 1) / max(0.001, time.monotonic() - first), 1)
                    if count > 1
                    else '-',
                    flush=True,
                )
                return
        raise AssertionError((target, self.page, s.frames))


def run():
    assert os.geteuid() == 0 and __debug__
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    home = guard.idle()
    assert not any(os.path.lexists(f) for f in (TALK, PENDING, BUSY))
    t = Touch()
    with session.Session("minicpm_go") as s:
        t.wait(s, home, 'home', 2)
        t.tap("home", 512, 35)
        t.wait(s, home, 'common')
        t.tap("common", 114, 190)
        t.wait(s, home, 'live', 13)
        assert BUSY.exists()
        # Only tap the shutter on a positively identified live view.
        t.tap("live", 154, 424)
        t.wait(s, home, 'captured')
        assert not BUSY.exists()
        t.tap("captured", 85, 424)
        t.wait(s, home, 'live', 8)
        t.tap('live', 34, 35)
        t.wait(s, home, 'common')
        until = time.monotonic() + 6
        while BUSY.exists() and time.monotonic() < until:
            assert s.step(t.display, t, 0.05)
        assert not BUSY.exists()
        s.request_stop()
        until = time.monotonic() + 5
        while s.step(t.display, t, 0.05):
            assert time.monotonic() < until
        assert s.proc.wait(timeout=3) == 0
    assert not BUSY.exists() and guard.idle() == home
    print("PASS live UI - one shutter, retake, close, released")


if __name__ == "__main__":
    assert sys.argv[1:] == ['--local-camera-only']
    run()
