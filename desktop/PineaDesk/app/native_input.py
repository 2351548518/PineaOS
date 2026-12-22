"""One private touch stream for one native display client. No device writes or event log."""

import os
import stat
import struct
import tempfile
from pathlib import Path
from navigation import EdgeFilter

EVENT = struct.Struct("@llHHi")
RUNTIME = Path("/run/pineadesk")
DEVICE = "/dev/input/event1"


# A normal touch starts immediately. Only edge taps are deferred until lift.
class Contacts:
    def __init__(self, emit):
        self.action = None
        self.emit = emit
        self.edge = EdgeFilter(self.navigate)
        self.last = None
        self.blocked = True

    def navigate(self, action):
        self.action = action

    def sample(self, x, y, down):
        if self.blocked or self.action:
            self.blocked = bool(down)
            return
        if down and not (0 <= x < 640 and 0 <= y < 480):
            return
        sampled = self.edge(x, y, bool(down))
        if self.action:
            return
        sx, sy, press = sampled
        if press:
            if (sx, sy) != self.last:
                self.emit(sx, sy, 1)
                self.last = (sx, sy)
            if not down:  # deferred stationary edge tap
                self.emit(sx, sy, 0)
                self.last = None
        elif self.last:
            self.emit(*self.last, 0)
            self.last = None


def packet(x, y, down):
    if not (0 <= x < 640 and 0 <= y < 480 and down in (0, 1)):
        raise ValueError("Invalid touch")
    # The SDK sets max X to 368 when a FIFO has no EVIOCGABS metadata.
    return b"".join(
        EVENT.pack(0, 0, *row)
        for row in ((3, 53, 367 - y), (3, 54, x), (1, 330, int(down)), (0, 0, 0))
    )


class Stream:
    def __init__(self, touch):
        self.touch = touch
        self.fd = None
        self.contacts = Contacts(self.write)
        self.checked = False
        self.next = 0.0
        self.pressed = False
        self.count = 0

    def __enter__(self):
        info = RUNTIME.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid or info.st_mode & 0o077:
            raise ValueError("Insecure runtime")
        self.folder = tempfile.TemporaryDirectory(prefix="native-input-", dir=RUNTIME)
        try:
            self.path = Path(self.folder.name) / "events"
            os.mkfifo(self.path, 0o600)
            self.fd = os.open(self.path, os.O_NONBLOCK | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
            self.meta = os.fstat(self.fd)
            if not stat.S_ISFIFO(self.meta.st_mode):
                raise RuntimeError("Private touch unavailable")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *args):
        if self.fd is not None:
            os.close(self.fd)
        self.fd = None
        self.folder.cleanup()

    def check(self, pid):
        actual = os.stat(f"/proc/{pid}/root" + DEVICE)
        if (
            not stat.S_ISFIFO(actual.st_mode)
            or not os.path.samestat(actual, self.meta)
            or not stat.S_ISCHR(os.stat(DEVICE).st_mode)
        ):
            raise RuntimeError("Touch namespace mismatch")
        self.checked = True

    def write(self, x, y, down):
        if (
            not self.checked
            or self.fd is None
            or not os.path.samestat(self.meta, os.fstat(self.fd))
        ):
            raise RuntimeError("Inactive touch stream")
        data = packet(x, y, down)
        if os.write(self.fd, data) != len(data):
            raise OSError("Partial touch")
        self.count += 1

    def tick(self, now, ready):
        if now < self.next or self.contacts.action:
            return self.contacts.action
        self.next = now + 0.008
        x, y, p = (
            self.touch.read0()
            if self.pressed and hasattr(self.touch, "read0")
            else self.touch.read()
        )
        self.pressed = bool(p)
        if ready and self.checked:
            self.contacts.sample(x, y, p)
        return self.contacts.action
