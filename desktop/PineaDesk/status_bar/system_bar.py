"""Activity capsule shared by the shell and the optional graphics plane.

The desktop host calls publish() every half second. Display clients consume
only expiring integer counters from tmpfs. No job text, screen pixels,
credentials or action coordinates cross this interface.
"""

from functools import lru_cache
import json
import math
import os
from pathlib import Path
import stat
import tempfile
import time

STATE = Path("/run/pineadesk/activity.json")
UI = Path("/var/lib/minicpm-go-ui")
DB = Path("/var/lib/minicpm-go/go.db")
CG = Path("/sys/fs/cgroup/system.slice")
PROC = Path("/proc")
TTL = 3.0
PERIOD = 0.2
LIMITS = dict(
    voice=180, ai=100, gesture=1, running=99, review=99, queued=99, scheduled=99, pc_wait=99
)


def _read(path, limit):
    """Bounded read, including for procfs and cgroupfs files reporting size 0."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return b""
        return stream.read(limit)


def _record(path, limit=512):
    try:
        data = json.loads(_read(path, limit))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _counts(data):
    if not isinstance(data, dict):
        return {}
    return {
        key: min(value, LIMITS[key])
        for key, value in data.items()
        if key in LIMITS and type(value) is int and value > 0
    }


def _member(unit):
    try:
        return int(_read(CG / (unit + ".service") / "cgroup.procs", 1024).split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def _birth(pid):
    # /proc/<pid>/stat field 22. The process name may contain spaces or ')'.
    fields = _read(PROC / str(pid) / "stat", 2048).rsplit(b") ", 1)[1].split()
    return None if fields[0] in (b"Z", b"X") else fields[19].decode("ascii")


def _talk(now):
    data = _record(UI / "talk.json")
    pid, until = data.get("pid"), data.get("until")
    if type(pid) is not int or pid <= 0 or type(until) not in (int, float):
        return 0
    try:
        left = until - now
        if 0 < left <= 180 and _birth(pid) == data.get("start") and data.get("start"):
            return math.ceil(left)
    except (OSError, IndexError, ValueError, OverflowError):
        pass
    return 0


def _gesture(pid):
    # gesture-status.json is a history report, not a liveness signal. Require
    # a live service and ignore a previous task's final report during startup.
    report = UI / "gesture-status.json"
    try:
        born = _birth(pid)
        if born is None:
            return {}
        started = int(born) / os.sysconf("SC_CLK_TCK")
        age = time.clock_gettime(time.CLOCK_BOOTTIME) - started
        if 0 <= time.time() - report.stat().st_mtime <= age + 0.03:
            data = _record(report, 16384)
            done = data.get("done")
            if data.get("operator") is True and type(done) is int and 0 <= done < 100:
                return {"ai": done + 1}
    except (AttributeError, OSError, IndexError, ValueError, OverflowError):
        pass
    return {"gesture": 1}


def _revision(path, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if not stat.S_ISREG(info.st_mode):
        raise OSError("Invalid SQLite file")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=1)
def _job_rows(path, revision):
    """Cache only state and integer due times, never a connection or cursor."""
    import sqlite3

    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.005)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""SELECT state, due FROM jobs INDEXED BY job_due
                          WHERE state IN ('running','review','queued','pc_wait') LIMIT 64""")
        return tuple((state, due if type(due) is int else 0) for state, due in rows)
    finally:
        db.close()


def _jobs(owner=None):
    """Catch WAL commits on the next tick, with a TTL fallback for coarse mtimes."""
    import sqlite3

    try:
        if not stat.S_ISDIR(DB.parent.lstat().st_mode):
            raise OSError("Invalid SQLite directory")
        main = _revision(DB)
        wal = _revision(Path(str(DB) + "-wal"), optional=True)
        # Linux SQLite adjusts WAL ownership even on a read-only open. That
        # updates ctime, not mtime or contents. Do not invalidate our own read.
        if wal is not None:
            wal = wal[:-1]
        _revision(Path(str(DB) + "-shm"), optional=True)
        revision = (owner, main, wal, time.monotonic() // TTL)
        rows = _job_rows(DB, revision)
    except (sqlite3.Error, OSError, ValueError):
        _job_rows.cache_clear()
        return {}
    # A task can become due even when SQLite hasn't changed at all.
    now = int(time.time())
    counts = {}
    for state, due in rows:
        if state == "queued" and due > now:
            state = "scheduled"
        counts[state] = counts.get(state, 0) + 1
    return counts


def sample():
    """Service-side collection only. The job daemon itself is never a task."""
    result = {}
    owner = _member("minicpm-go")
    if owner:
        try:
            result.update(_jobs(owner))
        except (ImportError, OSError, ValueError):
            _job_rows.cache_clear()
    else:
        _job_rows.cache_clear()
    pid = _member("minicpm-go-gesture")
    if pid > 0:
        result.update(_gesture(pid))
    seconds = _talk(time.monotonic())
    if seconds:
        result["voice"] = seconds
    return result


def publish(data=None, *, path=STATE):
    """Refresh every 0.5–1s from the host, with no writes while idle."""
    state = _counts(sample() if data is None else data)
    if not state:
        path.unlink(missing_ok=True)
        return {}
    raw = json.dumps([time.monotonic(), state], separators=(",", ":")).encode("ascii")
    fd, name = tempfile.mkstemp(prefix=".activity-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return state


def _snapshot(path, now):
    try:
        stamp, data = json.loads(_read(path, 512))
        if type(stamp) in (int, float) and 0 <= now - stamp < TTL:
            state = _counts(data)
            if "voice" in state:
                state["voice"] -= int(now - stamp)
                if state["voice"] <= 0:
                    del state["voice"]
            return state
    except (OSError, TypeError, ValueError, OverflowError, RecursionError):
        pass
    return {}


def _label(state):
    if not state:
        return None
    if state.get("voice"):
        minutes, secs = divmod(state["voice"], 60)
        text = f"后台语音 {minutes}:{secs:02}"
        if state.get("ai"):
            text = "语音 · AI 操作"
        elif state.get("gesture"):
            text = "语音 · 手势"
        return ("voice", text)
    if state.get("ai"):
        done = state["ai"] - 1
        return ("ai", f"AI 已操作 {done}" if done else "AI 读屏中")
    if state.get("gesture"):
        return ("gesture", "手势执行中")
    for key, title in (
        ("running", "任务执行"),
        ("review", "待确认"),
        ("queued", "排队中"),
        ("pc_wait", "等电脑"),
        ("scheduled", "已定时"),
    ):
        if state.get(key):
            return (key, f"{title} · {state[key]}")
    return None


# Coordinates exclude the desktop pet, its chat bubble and the settings button.
W, H = 112, 20
LEFT = (264, 131)
COLORS = {
    "voice": (255, 101, 115),
    "ai": (122, 226, 255),
    "gesture": (191, 162, 255),
    "running": (70, 237, 187),
    "review": (255, 195, 90),
    "queued": (157, 198, 255),
    "pc_wait": (255, 189, 111),
    "scheduled": (173, 214, 243),
}


@lru_cache(maxsize=8)
def _spans(label, channels, home):
    """Cache small strips of artwork only, never the foreground underneath."""
    from PIL import Image, ImageDraw
    from desktop_ui import _center

    kind, title = label
    accent = COLORS[kind]
    left = LEFT[home]
    strip = Image.new("RGB" if channels == 3 else "RGBA", (640, H))
    draw = ImageDraw.Draw(strip)
    # A quiet stationary band avoids periodic full-screen invalidation.
    for x in range(640):
        t = abs(x - 320) / 320
        shade = tuple(round(a + (b - a) * t) for a, b in zip(accent, (87, 103, 235)))
        draw.line((x, 0, x, 1), shade)
    draw.rounded_rectangle((left, -10, left + W - 1, H - 1), radius=10, fill="#092636")
    x, y = left + 13, 9
    if kind == "voice":
        draw.rounded_rectangle((x - 2, y - 6, x + 2, y + 1), 2, accent)
        draw.arc((x - 5, y - 5, x + 5, y + 4), 0, 180, accent, 1)
        draw.line((x, y + 4, x, y + 6), accent)
        draw.line((x - 2, y + 6, x + 2, y + 6), accent)
    elif kind == "ai":
        draw.polygon(
            [
                (x, y - 6),
                (x + 2, y - 2),
                (x + 6, y),
                (x + 2, y + 2),
                (x, y + 6),
                (x - 2, y + 2),
                (x - 6, y),
                (x - 2, y - 2),
            ],
            accent,
        )
    elif kind == "review":
        draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=accent)
        draw.line((x, y - 3, x, y), fill="#092636", width=2)
        draw.point((x, y + 3), fill="#092636")
    else:
        draw.arc((x - 5, y - 5, x + 5, y + 5), 30, 330, accent, 2)
        draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=accent)
    _center(draw, left + 64, 9, title, 13, "#FFFFFF", 89)
    raw = strip.tobytes()
    spans = [(0, raw[: 640 * 2 * channels])]
    for row in range(2, H):
        # Full-width beam on the first two lines, then the rounded capsule.
        inset = (0, 0, 0, 1, 1, 2, 3, 4, 5, 7)[row - 10] if row >= 10 else 0
        begin = (640 * row + left + inset) * channels
        spans.append((begin, raw[begin : begin + (W - 2 * inset) * channels]))
    return tuple(spans)


@lru_cache(maxsize=2)
def _pixels(label):
    pixels = {}
    for start, span in _spans(label, 3, False):
        for i in range(0, len(span), 3):
            y, x = divmod((start + i) // 3, 640)
            r, g, b = span[i : i + 3]
            pixels[x * 480 + 479 - y] = 0xFF000000 | (r << 16) | (g << 8) | b
    return pixels


def _over(data, origin, runs):
    source = memoryview(data)
    parts, previous = [], 0
    for offset, pixels in runs:
        begin = origin + offset
        parts.extend((source[previous:begin], pixels))
        previous = begin + len(pixels)
    parts.append(source[previous:])
    return b"".join(parts)


def compose(op, data, bar=None, *, home=False, header=None, pet=None):
    """Composite pet and activity art together, keeping the clean source available."""
    channels = 3 if op == b"R" else 4 if op == b"Q" else 0
    if not channels or len(data) != channels * 640 * 480:
        return data
    capsule = _spans(bar._label, channels, bool(home)) if bar and bar.active else ()
    if capsule or pet is not None:
        # The compatibility/recovery shell and Windows tests can run without
        # the optional Rust extension or with an older ABI.
        try:
            from native_blit import compose_ui
        except (ImportError, OSError):
            pass
        else:
            result = compose_ui(data, header, pet, capsule)
            if result is not None:
                return result
    if header is not None:
        if channels != 3 or len(header) != 640 * 122 * 3:
            raise ValueError("Invalid UI header")
        data = b"".join((header, memoryview(data)[len(header) :]))
    if pet is not None:
        data = _over(data, *pet)
    if capsule:
        data = _over(data, 0, capsule)
    return data


class SystemBar:
    def __init__(self, path=STATE, *, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self.state = {}
        self._label = None
        self._after = 0.0

    @property
    def active(self):
        return bool(self._label)

    def poll(self):
        """True only on a visible transition, including the final clear."""
        now = self.clock()
        if now < self._after:
            return False
        self._after = now + PERIOD
        self.state = _snapshot(self.path, now)
        label = _label(self.state)
        if label == self._label:
            return False
        self._label = label
        return True

    def hit(self, x, y, home=False):
        return self.active and LEFT[home] <= x < LEFT[home] + W and 0 <= y < H + 7

    def paint(self, op, data, home=False):
        return compose(op, data, self, home=home)

    def pixels(self):
        """Immutable-by-contract AR24 artwork for exclusive_pet.Patch."""
        return _pixels(self._label) if self.active else {}
