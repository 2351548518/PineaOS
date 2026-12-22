"""On-board check of the installed Rust UI via PineaDesk's real Session.

Only private, synthetic touch events and a memfd display sink are used. Never
persist or print a frame. No shell, microphone, camera, or model is started.
The separate opt-in PTY test is terminal::tests::terminal_local_service.
Run with /usr/local/bin/python3 -IB tests/qa_installed_launch.py while idle at home.
"""

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
APP = Path("/maixapp/apps/minicpm_go")
DESK = Path("/maixapp/apps/pinea_desk")
ELF = APP / "go-ui53"
PENDING = Path("/run/pineadesk/go-handoff")
TALK = Path("/var/lib/minicpm-go-ui/talk.json")
BUSY = Path("/maixapp/modelbest/run/busy")
PAGE_MARK = bytes.fromhex("7acabb")
TINT = bytes.fromhex("d4f3ea")
TEAL = bytes.fromhex("096e65")
MINT = bytes.fromhex("087e70")


def pixel(buf, x, y):
    k = (640 * y + x) * 3
    return buf[k : k + 3]


def controls(buf):
    """Recognize non-personal static chrome; never retain a chat region."""
    if pixel(buf, 407, 430) == TEAL and pixel(buf, 36, 27) == bytes.fromhex("132f3d"):
        return "home"
    if pixel(buf, 443, 120) == bytes.fromhex("113c44") and pixel(buf, 517, 18) == TINT:
        return "workspace"
    if pixel(buf, 260, 411) == MINT and pixel(buf, 501, 22) == TINT:
        return "video-consent"
    if pixel(buf, 517, 18) == TINT:
        if pixel(buf, 416, 22) == bytes.fromhex("f0f5f7"):
            if pixel(buf, 30, 120) == PAGE_MARK:
                return "sessions"
            if any(pixel(buf, 30, y) in (PAGE_MARK, bytes.fromhex("da5667")) for y in (199, 278)):
                return "policy"
        if pixel(buf, 30, 120) == PAGE_MARK and pixel(buf, 338, 120) == PAGE_MARK:
            if pixel(buf, 30, 199) != PAGE_MARK:
                return "unknown"
            return "tools" if pixel(buf, 30, 278) == PAGE_MARK else "tools-last"
        if pixel(buf, 348, 427) == TINT:
            return "feature"
    return "unknown"


def static_digest(buf, x, y, w, h):
    digest = hashlib.blake2b(digest_size=16)
    for line in range(y, y + h):
        k = (640 * line + x) * 3
        digest.update(buf[k : k + w * 3])
    return digest.digest()


class Probe:
    def __init__(self, client, home, state):
        self.client = client
        self.home, self.state = home, state
        self.queue = deque()
        self.proc = Path("/proc") / str(client.proc.pid)
        self.first = None
        self.title = self.pager = None
        self.page = ""
        self.seen = []
        self.peak = 0

    def read(self):
        return self.queue.popleft() if self.queue else (0, 0, False)

    def read_idle(self):
        if not self.queue:
            time.sleep(0.012)
        return self.read()

    def available(self):
        return bool(self.queue)

    def display(self, op, buf):
        assert op == b"R" and len(buf) == 640 * 480 * 3
        if self.first is None:
            self.first = round((time.monotonic() - self.client.started) * 1000, 2)
        self.page = controls(buf)
        self.title = self.pager = None
        if self.page == "feature":
            # The two static activity headers must match their workspace routes.
            self.title = static_digest(buf, 75, 15, 215, 40)
        if self.page.startswith("tools"):
            self.pager = static_digest(buf, 278, 411, 84, 45)

    def guard(self):
        assert self.state.read_text().strip() == self.home, "desktop changed"
        assert not any(os.path.lexists(p) for p in (PENDING, BUSY, TALK)), "device busy"
        s = self.client
        assert not (s.parked or s.quick_settings or s.leaving or s.flow or s.open_after)
        assert (self.proc / "exe").resolve() == ELF, "unexpected frontend"
        maps = (self.proc / "maps").read_bytes()
        assert b"libpython" not in maps and b"/PIL/" not in maps and b"/_imaging" not in maps
        for task in (self.proc / "task").iterdir():
            try:
                assert not (task / "children").read_bytes().strip(), "unexpected UI subprocess"
            except FileNotFoundError:
                pass  # a worker thread exited while sampling
        status = (self.proc / "status").read_bytes().splitlines()
        rss = next(int(x.split()[1]) for x in status if x.startswith(b"VmRSS:"))
        self.peak = max(rss, self.peak)

    def wait(self, expected, at_least):
        deadline = time.monotonic() + 6
        s = self.client
        while time.monotonic() < deadline:
            assert s.step(self.display, self, 0.04), "unexpected exit"
            if not self.queue and s.ready and s.frames >= at_least and self.page == expected:
                self.guard()
                self.seen.append(expected)
                return
        raise AssertionError(("wrong native page", expected, self.page, s.frames))

    def tap(self, x, y, expected):
        self.guard()
        assert not self.queue
        self.queue.extend([(x, y, True), (x, y, False)])
        self.wait(expected, self.client.frames + 1)


def launch(session, check, entry, references):
    mark = check.idle()
    assert not any(os.path.lexists(p) for p in (PENDING, BUSY, TALK))
    with session.Session("minicpm_go") as s:
        s.activity_page = {"B1": True, "B2": "@ai"}.get(entry, False)
        p = Probe(s, mark, check.BOARD)
        if entry == "home":
            p.wait("home", 2)
            p.tap(36, 34, "workspace")
            p.tap(534, 125, "sessions")
            p.tap(35, 35, "workspace")
            p.tap(145, 426, "policy")
            p.tap(35, 35, "workspace")
            for route, x, y in (("B1", 450, 210), ("B2", 132, 353)):
                p.tap(x, y, "feature")
                references[route] = p.title
                p.tap(38, 35, "workspace")
            assert references["B1"] != references["B2"]
            p.tap(467, 352, "tools")
            # Terminal entry is on row 2. A separate Rust test exercises the
            # live local shell. This real client only navigates static menus.
            assert pixel(s.buffer, 30, 199) == PAGE_MARK
            pages = {p.pager}
            for expected in ("tools", "tools", "tools-last"):
                p.tap(543, 431, expected)
                assert p.pager not in pages
                pages.add(p.pager)
            last = p.pager
            # Only the lower left tool on the confirmed last page is video.
            p.tap(138, 196, "video-consent")
            p.tap(93, 425, "tools-last")  # cancel, never grant
            assert p.pager == last
            p.tap(37, 35, "workspace")
            p.tap(550, 34, "home")
            p.tap(44, 432, "tools")
            p.tap(37, 35, "home")
        else:
            p.wait("feature", 2)
            assert p.title == references[entry], "activity went to the wrong native page"
            p.tap(35, 34, "home")
        assert not s.activity_page
        p.guard()
        report = dict(
            entry=entry,
            exe=ELF.name,
            first_ms=p.first,
            peak_rss_KiB=p.peak,
            frames=s.frames,
            pages=p.seen,
            python_ui=False,
        )
        s.request_stop()
        deadline = time.monotonic() + 6
        while s.step(p.display, p, 0.05):
            assert time.monotonic() < deadline
        assert s.proc.wait(timeout=4) == 0 and s.finished
    assert check.idle() == mark
    print(json.dumps(report), flush=True)


def main():
    if not __debug__ or os.geteuid() != 0:
        raise RuntimeError("Requires an idle board and assertions enabled")
    sys.path[:0] = [str(ROOT / "tools"), str(DESK)]
    import release_service_isolation as check
    import session

    assert session.go_native53(APP) and session.verified("minicpm_go")
    assert not (APP / "panel.py").exists() and (APP / "headless54.py").is_file()
    with ELF.open("rb") as file:
        header = file.read(20)
    assert header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\xb7\0"
    # This variable is local to this QA process and its own private sessions.
    os.environ["GO54_NO_CAPTURE"] = "1"
    refs = {}
    for entry in ("home", "B1", "B2"):
        launch(session, check, entry, refs)


if __name__ == "__main__":
    main()
