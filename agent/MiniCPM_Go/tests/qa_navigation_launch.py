"""On-board check of the v55 native navigation via PineaDesk's real Session.

Only private, synthetic touch events and a memfd display sink are used. Never
persist or print a frame. No shell, microphone, camera, or model is started.
The separate opt-in PTY test is terminal::tests::terminal_local_service.
Run with /usr/local/bin/python3 -IB tests/qa_navigation_launch.py while idle at home.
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


CARD = bytes.fromhex("ffffff")
BG = bytes.fromhex("f0f5f7")
LINE = bytes.fromhex("dbe7e9")
TEXT = bytes.fromhex("132f3d")
TRACK = bytes.fromhex("dfebec")
DEEP = bytes.fromhex("113c44")
DANGER = bytes.fromhex("da5667")
PALETTE = {k: bytes.fromhex(s) for k, s in zip("jbia", ("d9f5ed", "e1f0ff", "ede8ff", "fff0dc"))}
# Geometry and icon surface colours identify all three tabs without OCR.
TABS = ("common", "workspace", "extensions")
GRID = ("jjjbbiajb", "bbjjaiaij", "bjbibjaij")


def pixel(buf, x, y):
    k = (640 * y + x) * 3
    return buf[k : k + 3]


def controls(buf, origin=""):
    """Match fixed chrome only, ignoring personal text and processing frames."""
    if pixel(buf, 204, 422) == DEEP:
        return "loading"
    if pixel(buf, 511, 416) == TEAL and pixel(buf, 266, 405) == BG and pixel(buf, 42, 432) == TEAL:
        assert pixel(buf, 258, 26) == bytes.fromhex("e5f8f2"), "missing companion badge"
        return "home"
    if pixel(buf, 546, 20) == TINT and pixel(buf, 44, 430) == MINT and pixel(buf, 486, 26) == TINT:
        return "pets"
    if (
        pixel(buf, 20, 123) == bytes.fromhex("d8f3e9")
        and pixel(buf, 320, 201) == bytes.fromhex("eff5f6")
        and pixel(buf, 588, 429) == bytes.fromhex("ddf5ef")
    ):
        return "pet-settings"
    if pixel(buf, 320, 201) == bytes.fromhex("abafb0"):
        if pixel(buf, 351, 306) == bytes.fromhex("b6b6b6") and pixel(buf, 620, 373) == CARD:
            return "pet-picker"
        if pixel(buf, 588, 429) == MINT and pixel(buf, 615, 315) == CARD:
            return "pet-confirm"
    if pixel(buf, 260, 411) == MINT and pixel(buf, 501, 22) == TINT:
        return "video-consent"
    if pixel(buf, 608, 25) == TINT:
        # Shared IME default: wide white T9 keys, punctuation on the right.
        if (
            pixel(buf, 385, 31) == BG
            and pixel(buf, 470, 424) == MINT
            and pixel(buf, 23, 429) == LINE
            and pixel(buf, 188, 212) == CARD
            and pixel(buf, 588, 216) == LINE
        ):
            return "ai-input"
        if pixel(buf, 366, 31) == BG and pixel(buf, 503, 31) == TINT:
            return "tasks"
    tabs = [pixel(buf, 44 + i * 200, 108) for i in range(3)]
    if tabs.count(TEAL) == 1 and tabs.count(TRACK) == 2:
        n = tabs.index(TEAL)
        for i, colour in enumerate(GRID[n]):
            x, y = 116 + i % 3 * 204, 178 + i // 3 * 108
            if pixel(buf, x - 70, y) != CARD or pixel(buf, x + 17, y) != PALETTE[colour]:
                return "bad-grid"
        return TABS[n]
    if pixel(buf, 608, 25) == BG and pixel(buf, 30, 120) == PAGE_MARK:
        return "sessions"
    if pixel(buf, 608, 25) == TINT:
        # All three nested reads have the same reload/chat buttons. Check the
        # actual navigation source as well as card positions, not rendered
        # labels, readings or task contents. No button inside the list is hit.
        if pixel(buf, 415, 25) == BG:
            if origin == "tasks" and pixel(buf, 30, 199) == pixel(buf, 338, 199) == PAGE_MARK:
                return "background"
            if (
                origin == "common"
                and pixel(buf, 30, 277) == PAGE_MARK
                and pixel(buf, 338, 277) == BG
            ):
                return "metrics"
            if origin == "extensions" and any(
                pixel(buf, 30, y) in (PAGE_MARK, DANGER) for y in (199, 277)
            ):
                return "policy"
        if origin == "common" and pixel(buf, 33, 147) == DEEP and pixel(buf, 380, 106) == TINT:
            return "camera-options"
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
        self.chrome = None
        self.origin = ""
        self.icons = {}
        self.service_ms = []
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
        self.page = controls(buf, self.origin)
        self.chrome = None
        if self.page in ("tasks", "ai-input"):
            # Compare activity launch with in-app navigation by checking the
            # button margins. No title glyph, task row or account data is read.
            self.chrome = tuple(pixel(buf, x, 31) for x in (366, 503, 608))
        if self.page in TABS:
            icons = tuple(
                static_digest(buf, 102 + i % 3 * 204, 164 + i // 3 * 108, 28, 28) for i in range(9)
            )
            assert self.icons.setdefault(self.page, icons) == icons, (
                "tool grid changed unexpectedly"
            )

    def idle(self):
        assert self.state.read_text().strip() == self.home, "desktop changed"
        assert not any(os.path.lexists(p) for p in (PENDING, BUSY, TALK)), "device busy"
        s = self.client
        assert not (s.parked or s.quick_settings or s.leaving or s.flow or s.open_after)

    def guard(self):
        self.idle()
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
        started = time.monotonic()
        deadline = started + 9
        s = self.client
        stable = None
        while time.monotonic() < deadline:
            self.idle()
            assert s.step(self.display, self, 0.04), "unexpected exit"
            if self.queue or not s.ready or s.frames < at_least or self.page != expected:
                stable = None
                continue
            # A loading frame still belongs to the previous page. Wait for
            # the new page, then let Session answer several idle polls before
            # checking that the per-request bridge has been reaped.
            if stable is None:
                stable = time.monotonic()
            if time.monotonic() - stable < (0.14 if expected in ("home", "tasks") else 0.05):
                continue
            self.guard()
            self.seen.append(expected)
            if expected in ("sessions", "policy", "metrics", "background"):
                self.service_ms.append(round((stable - started) * 1000, 2))
            return
        raise AssertionError(("wrong native page", expected, self.page, s.frames))

    def tap(self, x, y, expected):
        self.guard()
        assert not self.queue
        self.origin = self.page
        self.queue.extend([(x, y, True), (x, y, False)])
        self.wait(expected, self.client.frames + 1)

    def swipe(self, x, end, expected):
        self.guard()
        assert not self.queue and self.page in (*TABS, "home")
        self.origin = self.page
        self.queue.extend(
            [(x, 235, True), ((x + end) // 2, 235, True), (end, 235, True), (end, 235, False)]
        )
        self.wait(expected, self.client.frames + 1)


def launch(session, check, entry, references):
    mark = check.idle()
    assert not any(os.path.lexists(p) for p in (PENDING, BUSY, TALK))
    with session.Session("minicpm_go") as s:
        s.activity_page = {"B1": True, "B2": "@ai"}.get(entry, False)
        p = Probe(s, mark, check.BOARD)
        if entry == "home":
            p.wait("home", 2)
            # Read UI chrome only. Dismiss the sheet and cancel the opt-in.
            p.tap(280, 35, "pets")
            p.tap(486, 30, "pet-settings")
            p.tap(490, 215, "pet-picker")
            p.tap(154, 128, "pet-settings")
            p.tap(280, 353, "pet-confirm")
            p.tap(134, 424, "pet-settings")
            p.tap(36, 34, "pets")
            p.tap(592, 33, "home")
            p.tap(35, 35, "sessions")
            p.tap(35, 35, "home")
            p.tap(450, 33, "tasks")
            references["B1"] = p.chrome
            p.tap(402, 34, "background")
            p.tap(35, 35, "tasks")
            assert p.chrome == references["B1"], "all sessions lost its parent task page"
            p.tap(35, 35, "home")
            p.tap(516, 34, "common")
            # Inspect all nine tile positions before hitting any tool. Files
            # can provision an empty folder, and the PTY starts a subprocess.
            # Both are identified by the grid above, never launched here.
            p.tap(115, 190, "camera-options")
            p.tap(35, 35, "common")  # never select an analysis/capture mode
            p.tap(320, 190, "video-consent")
            p.tap(35, 35, "common")  # never grant access
            p.tap(521, 412, "metrics")
            p.tap(35, 35, "common")
            p.tap(520, 294, "ai-input")
            references["B2"] = p.chrome
            assert references["B1"] != references["B2"]
            p.tap(35, 35, "common")
            p.tap(320, 105, "workspace")
            p.tap(512, 105, "extensions")
            assert len(set().union(*p.icons.values())) == 27, "missing or repeated graphical tool"
            p.tap(115, 190, "policy")
            p.tap(35, 35, "extensions")
            p.swipe(169, 412, "workspace")
            p.swipe(169, 412, "common")
            p.swipe(412, 169, "workspace")
            p.tap(35, 35, "home")
            p.swipe(412, 169, "common")
            p.tap(35, 35, "home")
            p.swipe(169, 412, "sessions")
            p.tap(35, 35, "home")
        else:
            expected = "tasks" if entry == "B1" else "ai-input"
            p.wait(expected, 2)
            assert p.chrome == references[entry], "activity went to the wrong native page"
            p.tap(35, 35, "home")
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
            service_ms=p.service_ms,
            icons=len(p.icons) * 9,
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
    assert not (APP / "panel.py").exists() and (APP / "bridge54.py").is_file()
    assert (APP / "headless54.py").is_file()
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
