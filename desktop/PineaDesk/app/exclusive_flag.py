"""Non-blocking activity indicator on the MaixCAM2 exclusive graphics plane.

No video frames or input events are captured. Only the transparent AR24 cells
in the top twenty rows can be reserved. The companion uses separate rows.
"""

from contextlib import ExitStack
import mmap
import os
from pathlib import Path
import stat
import time

import exclusive_pet as pet
from system_bar import SystemBar


def _candidate(root=Path("/proc")):
    """Infer an app ID only. present(full=True) must still verify sole ownership."""
    for proc in root.iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            exe = Path(os.readlink(proc / "exe"))
            if exe.name.startswith("python"):
                directory = Path(os.readlink(proc / "cwd"))
                if directory.parent != pet.APPS:
                    # Some Python entries start with an absolute script path.
                    if not pet._contact_owner(proc):
                        continue
                    with (proc / "cmdline").open("rb", buffering=0) as stream:
                        entry = next(
                            (
                                part
                                for part in stream.read(384).split(b"\0")[1:7]
                                if not part.startswith(b"-")
                            ),
                            b"",
                        )
                    directory = Path(os.fsdecode(entry)).parent
            else:
                directory = exe.parent
            app = directory.name
            if directory.parent != pet.APPS or not pet.target_id(app):
                continue
            token = pet.identity(int(proc.name), app, root)
            if token:
                return app, token
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _reserve(stack, pixels):
    """Acquire only page 0 of the known board mode. No PUT ioctls or modesets."""
    if not pixels or not all(0 <= i < pet.WIDTH * pet.HEIGHT and i % 480 >= 460 for i in pixels):
        raise pet.Busy("Unexpected status geometry")
    info = pet.STATE.lstat()
    if info.st_uid or info.st_mode & 0o077 or not stat.S_ISDIR(info.st_mode):
        raise pet.Busy("Unsafe runtime directory")
    fd = os.open(pet.FB, os.O_CLOEXEC | os.O_RDWR | os.O_NOFOLLOW)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if (
        not stat.S_ISCHR(info.st_mode)
        or (os.major(info.st_rdev), os.minor(info.st_rdev)) != (29, 0)
        or not pet.compatible(fd)
    ):
        raise pet.Busy("Incompatible graphics device")
    plane = stack.enter_context(
        mmap.mmap(fd, pet.LENGTH, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE)
    )
    words = stack.enter_context(memoryview(plane).cast("I"))
    patch = pet.Patch(words, [pixels])

    def restore():
        # If the display changed mode, the indexed offsets no longer apply.
        if patch.written and pet.compatible(fd):
            patch.restore()  # compare each cell before restoring it

    stack.callback(restore)
    return fd, patch


class ExclusiveFlag:
    """One instance per supervisor. tick() is called approximately twice a second."""

    def __init__(self):
        self.bar = SystemBar()
        self._stack = ExitStack()
        self._owner = self._patch = self._frame = None
        self._fd = None
        self._ready = self._retry = 0.0

    def close(self):
        """Clear owned pixels before opening a renderer or leaving the service."""
        self._owner = self._patch = self._frame = self._fd = None
        self._ready = self._retry = 0.0
        try:
            self._stack.close()
        except (OSError, ValueError, IndexError, BufferError):
            pass

    def tick(self, allowed: bool):
        try:
            if (
                allowed is not True
                or pet.NEXT.exists()
                or (pet.STATE / "inflight").exists()
                or (pet.STATE / "stock").exists()
            ):
                self.close()
                return False
            self.bar.poll()
            if not self.bar.active:
                self.close()
                return False
            if time.monotonic() < self._retry:
                return False
            if self._owner is None:
                self._owner = _candidate()
            if not self._owner or not pet.present(*self._owner, full=True, via_go=True):
                self.close()
                return False
            pixels = self.bar.pixels()
            if self._patch is None:
                self._fd, self._patch = _reserve(self._stack, pixels)
                # Wait across ticks, never sleep in the supervisor. A writer
                # arriving during the settle interval cancels the reservation.
                self._ready = time.monotonic() + 0.08
                return False
            if time.monotonic() < self._ready:
                return False
            if (
                not pet.compatible(self._fd)
                or not pet.present(*self._owner)
                or not self._patch.intact()
            ):
                raise pet.Busy("Owner or graphics layer changed")
            if pixels is not self._frame:
                self._patch.draw(pixels)
                self._frame = pixels
            return True
        except (
            pet.Busy,
            OSError,
            ValueError,
            RuntimeError,
            ImportError,
            AttributeError,
            BufferError,
            IndexError,
        ):
            self.close()
            self._retry = time.monotonic() + 2.0
            return False
