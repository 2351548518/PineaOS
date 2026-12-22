"""One optional Bluetooth mouse routed into the system's existing touch gate.

There is no input service, uinput device, grab, event log or background thread.
Only the foreground renderer can read the pointer. The cursor is added after
composition so it never becomes part of a screenshot, app surface or pet cache.
"""

from collections import deque
import os
from pathlib import Path
import select
import stat
import struct
import time
import weakref


REPORT = struct.Struct("@llHHi")  # struct input_event, native Linux ABI
BTN_LEFT = 0x110
BUS_BLUETOOTH = 5
RETRY = 2.0
WIDTH, HEIGHT = 640, 480


def _bitmap(text, bits=64):
    # The board's AArch64 kernel prints each long without leading zeroes.
    result = 0
    for word in text.split():
        result = (result << bits) | int(word, 16)
    return result


def _mouse(bus, rel, keys):
    # Never open a keyboard, including HID devices advertising both keys
    # and a mouse on a single event node. Separate mouse endpoints work.
    return (
        bus == BUS_BLUETOOTH
        and rel & 3 == 3
        and bool(keys & (1 << BTN_LEFT))
        and not (keys & ((1 << 59) - 2))
    )


def _verify(fd, dev):
    import fcntl

    info = os.fstat(fd)
    if not stat.S_ISCHR(info.st_mode) or info.st_rdev != dev:
        return False
    # Re-check the actual descriptor after hotplug, before reading anything.
    bus = struct.unpack_from("=H", fcntl.ioctl(fd, 0x80084502, bytes(8)))[0]
    rel = int.from_bytes(fcntl.ioctl(fd, 0x80084522, bytes(8)), "little")
    keys = int.from_bytes(fcntl.ioctl(fd, 0x80604521, bytes(96)), "little")
    return _mouse(bus, rel, keys)


def _open_mouse(sysdir=Path("/sys/class/input"), devdir=Path("/dev/input")):
    try:
        nodes = sorted(sysdir.glob("event[0-9]*"))
    except OSError:
        return None
    for node in nodes:
        fd = None
        try:
            if not node.name[5:].isdecimal():
                continue
            device = node / "device"
            bus = int((device / "id/bustype").read_text("ascii"), 16)
            if bus != BUS_BLUETOOTH:
                continue
            rel = _bitmap((device / "capabilities/rel").read_text("ascii"))
            if rel & 3 != 3:
                continue
            keys = _bitmap((device / "capabilities/key").read_text("ascii"))
            if not _mouse(bus, rel, keys):
                continue
            major, minor = (int(s) for s in (node / "dev").read_text("ascii").split(":"))
            if major != 13:
                continue
            fd = os.open(
                devdir / node.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
            )
            if _verify(fd, os.makedev(major, minor)):
                return fd
        except (OSError, ImportError, AttributeError, ValueError, OverflowError):
            pass
        if fd is not None:
            os.close(fd)
    return None


_ARROW = (
    "#",
    "##",
    "#.#",
    "#..#",
    "#...#",
    "#....#",
    "#.....#",
    "#......#",
    "#.......#",
    "#........#",
    "#.........#",
    "#..........#",
    "#...........#",
    "#............#",
    "#.............#",
    "#..............#",
    "#.........#######",
    "#....##...#",
    "#...# #....#",
    "#..#   #...#",
    "#.#    #....#",
    "##      #...#",
    "#       #....#",
    "         #..#",
    "         ###",
)


def _sprite(channels, pressed):
    alpha = b"\xff" if channels == 4 else b""
    outline = b"\x0b\x24\x32" + alpha
    fill = (b"\x55\xf7\xd7" if pressed else b"\xff\xff\xff") + alpha
    return [
        (y, start, b"".join(outline if p == "#" else fill for p in part))
        for y, row in enumerate(_ARROW)
        for start, part in _runs(row)
    ]


def _runs(row):
    offset = 0
    for part in row.split():
        offset = row.index(part, offset)
        yield offset, part
        offset += len(part)


class Pointer:
    """TouchScreen-compatible adapter, polled only by existing foreground reads."""

    def __init__(self, host, touch):
        self.host = weakref.ref(host)
        self.touch = touch
        self.fd = None
        self.probe = 0.0
        self.x, self.y = WIDTH // 2, HEIGHT // 2
        self.pending = deque()
        self.sprites = {}
        self.finger = self.block = self.visible = self.down = self.button = False
        self.dirty = False
        self.due = 0.0
        self._reset()

    def _reset(self):
        self.dx = self.dy = 0
        self.change = None

    def disconnect(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None
        self.probe = time.monotonic() + RETRY
        self.pending.clear()
        self._reset()
        self.visible = self.down = self.button = self.block = False

    def close(self):
        self.disconnect()
        self.touch.close()
        self.touch = None

    def _packet(self, data):
        for _, _, kind, code, value in REPORT.iter_unpack(data):
            if kind == 2:  # EV_REL
                if code == 0:
                    self.dx += value
                elif code == 1:
                    self.dy += value
            elif kind == 1 and code == BTN_LEFT and value in (0, 1):
                self.change = bool(value)
            elif kind == 0 and code == 3:  # SYN_DROPPED: never infer a click
                raise OSError("Lost mouse state")
            elif kind == 0 and code == 0:  # SYN_REPORT
                if self.dx or self.dy or self.change is not None:
                    # Merge adjacent motion only. A fast click must reach the
                    # touch path as two distinct samples even in a single read.
                    if self.change is None and self.pending and self.pending[-1][2] is None:
                        dx, dy, _ = self.pending.pop()
                        self.dx += dx
                        self.dy += dy
                    self.pending.append((self.dx, self.dy, self.change))
                self._reset()

    def _drain(self):
        if self.fd is None:
            if time.monotonic() < self.probe:
                return
            self.probe = time.monotonic() + RETRY
            self.fd = _open_mouse()
            if self.fd is None:
                return
        if self.pending:
            return
        try:
            for _ in range(4):
                data = os.read(self.fd, 64 * REPORT.size)
                if not data or len(data) % REPORT.size:
                    raise OSError("Disconnected")
                self._packet(data)
                if len(self.pending) > 1:
                    break
        except BlockingIOError:
            pass
        except OSError:
            self.disconnect()

    def _sample(self, touch):
        old = self.visible, self.x, self.y, self.down
        self._drain()
        if self.fd is None and not old[0]:
            self.finger = bool(touch[2])
            return touch
        if touch[2] or self.finger:
            # A physical contact owns the whole gesture. Absorb queued mouse
            # presses during it and do not revive a held button at finger-up.
            while self.pending:
                _, _, change = self.pending.popleft()
                if change is not None:
                    self.button = change
            self.block = self.button
            self.visible = self.down = False
            self.finger = bool(touch[2])
            # Release at the pointer's own coordinates before a new contact.
            result = (old[1], old[2], 0) if old[3] else touch
        else:
            if self.pending:
                dx, dy, change = self.pending.popleft()
                if change is not None:
                    self.button = change
                if self.block:
                    self.block = self.button
                else:
                    self.x = max(0, min(WIDTH - 1, self.x + dx))
                    self.y = max(0, min(HEIGHT - 1, self.y + dy))
                    self.visible = True
                    self.down = self.button
            result = (self.x, self.y, int(self.down)) if self.visible or old[3] else touch
        if old != (self.visible, self.x, self.y, self.down):
            self.dirty = True
        if self.dirty and (not self.visible or time.monotonic() >= self.due):
            self.dirty = False
            host = self.host()
            if host is not None:
                host.refresh_pointer()
            self.due = time.monotonic() + 1 / 60
        return result

    def read(self):
        return self._sample(self.touch.read())

    def read0(self):
        return self._sample(getattr(self.touch, "read0", self.touch.read)())

    def wait(self, ms, extra=None):
        if self.pending:
            return True
        if self.fd is None:
            return False
        host = self.host()
        touch_fd = getattr(host, "touch_wait_fd", None)
        files = [self.fd]
        if touch_fd is not None:
            files.append(touch_fd)
        else:
            ms = min(ms, 14)
        if extra is not None:
            files.append(extra)
        timeout = max(0.0, ms * 0.001)
        if self.dirty:
            timeout = min(timeout, max(0.0, self.due - time.monotonic()))
        return bool(select.select(files, [], [], timeout)[0] or self.dirty)

    def available(self, ms=0):
        if self.fd is not None:
            try:
                if self.wait(ms):
                    return True
                return self.touch.available(0)
            except (OSError, ValueError, TypeError):
                pass
        return self.touch.available(ms)

    def paint(self, pixels, rows=HEIGHT):
        """Copy once for scanout only. The shade slides in from y=rows-480."""
        if not self.visible or self.y >= rows:
            return pixels
        channels, rem = divmod(len(pixels), WIDTH * HEIGHT)
        if rem or channels not in (3, 4):
            return pixels
        key = channels, self.down
        if key not in self.sprites:
            self.sprites[key] = _sprite(*key)
        chunks = []
        last = 0
        source = memoryview(pixels)
        for y, x, part in self.sprites[key]:
            y += self.y + HEIGHT - rows
            x += self.x
            if y >= HEIGHT:
                break
            if x >= WIDTH:
                continue
            at = (y * WIDTH + x) * channels
            line = part[: (WIDTH - x) * channels]
            chunks.extend((source[last:at], line))
            last = at + len(line)
        chunks.append(source[last:])
        return b"".join(chunks)


class PointerPlane:
    """Keep the hardware shade's native plane; paint in logical coordinates."""

    def __init__(self, layer, pointer):
        self.layer = layer
        self.pointer = pointer

    def __getattr__(self, key):
        return getattr(self.layer, key)

    def show(self, pixels, rows):
        return self.layer.show(self.pointer.paint(pixels, rows), rows)
