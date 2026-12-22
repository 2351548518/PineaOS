"""Optional, display-only companion on the MaixCAM2 AR24 graphics plane.

Never opens input devices, obtains a VO frame, changes the FB mode or keeps
screen images. An opaque pixel, another writer, or a new foreground wins.
"""

from functools import lru_cache
import mmap
import os
from pathlib import Path
import signal
import stat
import struct
import sys
import time

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
from overlay import UI, _number, _settings, _sprite

APPS = Path("/maixapp/apps")
STATE = Path("/run/pineadesk")
NEXT = Path("/tmp/run_app.txt")
DISPLAY = Path("/proc/ax_proc/vo/display_status")
FB = "/dev/fb0"
TOUCH = "/dev/input/event1"  # compare fd symlink targets only, never open
WIDTH, HEIGHT, STRIDE = 480, 640, 1920
LENGTH = HEIGHT * STRIDE
MODE = (480, 640, 480, 1280, 0, 0, 32, 0, 8, 8, 0, 0, 8, 0, 24, 8, 0, 16, 8, 0)
STOP = False
SETTINGS_SHA256 = "4bae71d87725e526a012115f49057b928436033c582d9d4d7da02ef5d8005161"
# Keep the Go handoff narrower than an explicit launch from PineaDesk.
# Never import or execute code from a client to obtain this list.
GO_TARGETS = frozenset(
    {
        "benchmark",
        "imu_ahrs",
        "classifier",
        "find_blobs",
        "line_tracking",
        "ocr",
        "human_pose",
        "face_landmarks",
        "mono_depth_estimation",
        "yolo11_seg",
        "camera",
        "photos",
        "settings",
        "detector",
        "scan_qrcode",
        "face_tracking",
        "hand_landmarks",
        "face_emotion",
        "gesture_classifier",
        "human_pose_classifier",
        "tracker_counter",
        "yolo_obb",
    }
)
GESTURE_TARGETS = GO_TARGETS - {"camera", "photos", "settings", "scan_qrcode"}
# Current sources first. The previous observer is still installed on the board.
GESTURE_FILES = {
    "gesture_runner.py": ("3387b563f9a03743b1abe2245b3b84a19a4b6a7e67c1b6a913d37c8c26c8d414",),
    "observe.py": (
        "0ef6882899bb5a60c07da51c9b3763328af75dda7db6bad3d919fbc647c650f8",
        "8b93ad08994a055c0f8d4f27bdcb0cefaf2774b269835d673f5ccd6ade5f3f51",
        "7c7243a755aca38da43463150eb83058b90581a078feb4787cfac1d0b8c76140",
        "14eeca64e6dcf4e0b6b0a2c1e4ecdce2070c5cf10e922a6dee902ce7c625b3b4",
    ),
    "goal_operator.py": ("efb0347ffc34b59cf58c194b71957dd17b07ac5d511c61942ae5f5234bbba38f",),
    "gestures.py": ("93b752b695ba08902af06389ef29ab212a4d259e4af9dcd14925b7aeaa5c3f2f",),
}


def target_id(app, probe=False):
    if not (
        isinstance(app, str)
        and 0 < len(app) <= 64
        and app.isascii()
        and app[0].isalnum()
        and app.replace("_", "").replace("-", "").isalnum()
    ):
        return False
    return (app != "pinea_desk" or probe) and app not in {
        "basic",
        "launcher",
        "minicpm_go",
        "modelbest_update",
        "app_store",
    }


def enabled():
    state = _settings(UI / "pet.json")
    if state.get("exclusive") is not True or _number(state, "until", 0, 10**11) > time.time():
        return None
    from buddy_cat import get_skin, NAMES

    state["skin"] = get_skin(UI / "pet-skin.json", _number(state, "skin", 0, len(NAMES) - 1))
    return state


def _ticket_target(data):
    """Exact MaixCDK switch_app(id) format, including its empty start parameter."""
    fields = data.split(b"\n")
    if len(fields) != 4 or fields[2:] != [b"", b""]:
        return None
    path, name = fields[:2]
    if not name.isascii():
        return None
    app = name.decode("ascii")
    if not target_id(app):
        return None
    for entry in (app, "main.py", "main.sh"):
        expected = APPS / app / entry
        if (
            path == expected.as_posix().encode()
            and expected.resolve() == expected
            and expected.is_file()
        ):
            return app
    return None


def _ticket():
    fd = os.open(NEXT, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid
            or info.st_size > 512
            or info.st_nlink != 1
            or info.st_mode & 0o002
            or (info.st_mode & 0o020 and info.st_gid)
        ):
            return None
        ticket = os.read(fd, 513)
        if len(ticket) == info.st_size and _key(os.fstat(fd)) == _key(info):
            return _ticket_target(ticket)
    finally:
        os.close(fd)


def launch_go(index):
    """One passive check after the verified client has exited successfully."""
    if not enabled():
        return False
    app = _ticket()
    if app not in GO_TARGETS or app not in index:
        return False
    from registry import list_apps

    expected = index[app]
    if expected["id"] != app or not any(
        row["id"] == app and row["name"] == expected["name"] for row in list_apps()
    ):
        return False
    # Recheck the ticket after registry I/O. The daemon owns the original file.
    return launch(app, via_go=True)


def launch(app, *, via_go=False):
    """Called only after the official switch request has been accepted."""
    try:
        if not target_id(app) or not enabled() or _ticket() != app:
            return False
        import subprocess

        route = ["--go"] if via_go and app in GESTURE_TARGETS else []
        subprocess.Popen(
            [sys.executable, "-I", "-B", str(HERE / "exclusive_pet.py"), *route, "--follow", app],
            cwd="/",
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _contact_owner(proc):
    """PID identity only. Do not inspect a single input packet."""
    try:
        for fd in (proc / "fd").iterdir():
            try:
                if os.readlink(fd) == TOUCH:
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def _key(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_uid,
        info.st_gid,
        info.st_mode,
    )


@lru_cache(maxsize=1)
def _pinned_settings(entry, key):
    """Allow just the known group-writable factory ELF, once per inode version."""
    import hashlib

    digest = hashlib.sha256()
    with entry.open("rb") as stream:
        if _key(os.fstat(stream.fileno())) != key:
            return False
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
        return _key(os.fstat(stream.fileno())) == key and digest.hexdigest() == SETTINGS_SHA256


def _trusted(entry, directory):
    if entry.resolve() != entry:
        return False
    parent = directory.stat()
    if parent.st_uid or parent.st_mode & 0o022 or not stat.S_ISDIR(parent.st_mode):
        return False
    info = entry.stat()
    if info.st_uid or not stat.S_ISREG(info.st_mode):
        return False
    if not info.st_mode & 0o022:
        return True
    return (
        entry == APPS / "settings" / "settings"
        and not info.st_gid
        and stat.S_IMODE(info.st_mode) == 0o775
        and _pinned_settings(entry, _key(info))
    )


def identity(pid, app, root=Path("/proc")):
    """Require the expected ELF or a Python entry in the requested app directory."""
    proc, directory = root / str(pid), APPS / app
    try:
        exe = Path(os.readlink(proc / "exe"))
        if exe == directory / app:
            entry = exe
        elif exe.name.startswith("python") and exe.parent in (
            Path("/usr/bin"),
            Path("/usr/local/bin"),
        ):
            entry = directory / "main.py"
            with (proc / "cmdline").open("rb") as stream:
                parts = stream.read(384).split(b"\0")[1:7]
            while parts and parts[0] in (b"-I", b"-B", b"-u", b"-O", b"-E", b"-s"):
                parts.pop(0)
            if not parts or (
                parts[0] != os.fsencode(entry)
                and not (
                    parts[0] in (b"main.py", b"./main.py")
                    and os.readlink(proc / "cwd") == str(directory)
                )
            ):
                return None
        else:
            return None
        if not _trusted(entry, directory) or not _contact_owner(proc):
            return None
        born = (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19]
        return (pid, born)
    except (OSError, RuntimeError, ValueError, IndexError):
        return None


def _gesture_service(proc, app):
    """Identify only our short-lived Go helper, never a second foreground app."""
    import hashlib

    directory = APPS / "minicpm_go"
    try:
        if app not in GESTURE_TARGETS or proc.stat().st_uid:
            return False
        born = (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19]
        status = [line.split() for line in (proc / "status").read_text().splitlines()]
        if ["PPid:", "1"] not in status or ["Uid:", "0", "0", "0", "0"] not in status:
            return False
        memberships = (proc / "cgroup").read_text().splitlines()
        if not any(
            line.split(":", 2)[1:]
            in (
                ["", "/system.slice/minicpm-go-gesture.service"],
                ["name=systemd", "/system.slice/minicpm-go-gesture.service"],
            )
            for line in memberships
        ):
            return False
        if not os.path.samefile(proc / "exe", "/usr/local/bin/python3"):
            return False
        # Read just the fixed header written by background.start_gesture.
        # No coordinates or live contacts are needed for this check.
        prefix = (
            b"/usr/local/bin/python3\0-I\0-B\0"
            + os.fsencode(directory / "gesture_runner.py")
            + b'\0{"target": "'
            + app.encode("ascii")
            + b'", "actions": ['
        )
        with (proc / "cmdline").open("rb", buffering=0) as stream:
            if stream.read(len(prefix)) != prefix:
                return False
        for name, digests in GESTURE_FILES.items():
            entry = directory / name
            if (
                not _trusted(entry, directory)
                or entry.stat().st_size > 65536
                or hashlib.sha256(entry.read_bytes()).hexdigest() not in digests
            ):
                return False
        return (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19] == born
    except (OSError, ValueError, RuntimeError, IndexError):
        return False


def owner(app, root=Path("/proc"), *, via_go=False):
    try:
        pids = [int(p.name) for p in root.iterdir() if p.name.isdecimal() and _contact_owner(p)]
    except OSError:
        return None
    if via_go and len(pids) == 2 and app in GESTURE_TARGETS:
        pids = [pid for pid in pids if not _gesture_service(root / str(pid), app)]
    return identity(pids[0], app, root) if len(pids) == 1 else None


def present(app, token, full=False, *, via_go=False):
    if STOP or NEXT.exists() or (STATE / "stock").exists():
        return False
    if app == "pinea_desk":
        try:
            if (STATE / "state").read_text().strip() != f"{token[0]} home":
                return False
        except OSError:
            return False
    elif (STATE / "inflight").exists():
        return False
    return (owner(app, via_go=via_go) if full else identity(token[0], app)) == token


def geometry(var, fix, status):
    """Exact board allowlist. No program here issues a framebuffer PUT ioctl."""
    rows = [row.split() for row in status.splitlines()]
    return (
        sys.byteorder == "little"
        and len(var) >= 80
        and len(fix) >= 52
        and struct.unpack_from("<20I", var) == MODE
        and fix[:16].split(b"\0", 1)[0].strip() == b"Virtual FB"
        and struct.unpack_from("<I", fix, 24)[0] >= 2 * LENGTH
        and struct.unpack_from("<I", fix, 48)[0] == STRIDE
        and any(r[:6] == ["G", "0,0", "480x640", "AR24", "N", "N"] for r in rows)
    )


def compatible(fd):
    import fcntl

    var = fcntl.ioctl(fd, 0x4600, bytes(160))  # FBIOGET_VSCREENINFO
    fix = fcntl.ioctl(fd, 0x4602, bytes(96))  # FBIOGET_FSCREENINFO (ARM64)
    return geometry(var, fix, DISPLAY.read_text())


def _panel_flips_y():
    try:
        lines = Path("/boot/board").read_text().splitlines()
    except (OSError, UnicodeError):
        return False
    return {"id=maixcam2", "disp_flip=1", "disp_mirror=0"} <= set(lines)


def artwork(settings, position):
    """Prepare two tiny rotated sprites. Each offset addresses one aligned AR24 word."""
    size = (24, 28, 32)[_number(settings, "size", 1, 2)]
    right = position.get("side") != "left"
    x = 640 - 6 - size if right else 6
    y = max(121, min(369, _number(position, "y", 251, 479))) - size // 2
    from buddy_cat import NAMES

    skin = _number(settings, "skin", 0, len(NAMES) - 1)
    crown = _number(settings, "xp", 0, 10**11) >= 150
    pose = "rest" if _number(settings, "rest", 0, 10**11) > time.time() else "idle"
    # Match the calibrated AR24 control centre transform (window_surface.cpp).
    flipped = _panel_flips_y()
    frames = []
    for phase in (0,) if settings.get("quiet") is True or pose == "rest" else (0, 2):
        result = {}
        for start, run in _sprite(skin, size, crown, right, pose, phase, 4):
            row, col = divmod(start // 4, 640)
            for i in range(0, len(run), 4):
                r, g, b, _ = run[i : i + 4]
                # Landscape 640x480 to the portrait graphics layer.
                pixel = (x + col + i // 4) * WIDTH + (y + row if flipped else 479 - y - row)
                result[pixel] = (255 << 24) | (r << 16) | (g << 8) | b
        frames.append(result)
    return frames


class Busy(Exception):
    pass


class Patch:
    """Preserve only previously transparent pixels in the sprite's footprint."""

    def __init__(self, words, frames):
        self.words = words
        self.saved = {}
        self.written = {}
        for idx in sorted(set().union(*(frame.keys() for frame in frames))):
            if not 0 <= idx < WIDTH * HEIGHT:
                raise ValueError("Pixel outside the active graphics page")
            value = words[idx]
            # Display status reports AR24 (alpha byte 3), while the unusual
            # fb_var_screeninfo reports alpha byte 2. Require both to be clear.
            if value & 0xFFFF0000:
                raise Busy("Graphics cells not transparent")
            self.saved[idx] = value

    def intact(self):
        return all(self.words[i] == self.written.get(i, value) for i, value in self.saved.items())

    def draw(self, frame):
        if not self.intact():
            raise Busy("Graphics layer changed")
        for i, original in self.saved.items():
            old = self.written.get(i, original)
            new = frame.get(i, original)
            if old == new:
                continue
            if self.words[i] != old:
                raise Busy("Another writer arrived")
            # Register ownership before writing so exceptions can unwind.
            self.written[i] = new
            try:
                self.words[i] = new
            except BaseException:
                if self.words[i] == old and old != original:
                    self.written[i] = old
                raise
            if new == original:
                del self.written[i]
        if not self.intact():
            raise Busy("Write verification failed")

    def restore(self):
        restored = 0
        error = None
        for i, expected in self.written.items():
            try:
                if self.words[i] == expected:
                    self.words[i] = self.saved[i]
                    restored += 1
            except (OSError, ValueError, IndexError) as exc:
                error = exc
        self.written.clear()
        if error:
            raise error
        return restored


def display(words, frames, allowed, seconds=None, report=None):
    """One owner, one display interval. Never repaint over a changed cell."""
    if not allowed(True):
        raise Busy("Foreground unavailable")
    patch = Patch(words, frames)
    time.sleep(0.08)
    if not allowed(True):
        raise Busy("Foreground changed")
    previous = -1
    start = time.monotonic()
    due = start + 1
    try:
        while True:
            now = time.monotonic()
            if seconds is not None and now - start >= seconds:
                break
            full = now >= due
            if not allowed(full) or not patch.intact():
                break
            if full:
                due = now + 1
            frame = int(len(frames) > 1 and (now - start) % 4.5 >= 4.30)
            if previous != frame:
                patch.draw(frames[frame])
                previous = frame
                if report:
                    report("draw", len(patch.written))
            time.sleep(0.12)
    finally:
        count = patch.restore()
        if report:
            report("restore", count, "verified", patch.intact())


def interrupted(*_):
    global STOP
    STOP = True


def run(app, seconds=None, *, via_go=False):
    probe = seconds is not None
    via_go = via_go and not probe and app in GESTURE_TARGETS
    if not target_id(app, probe) or (probe and not 0.1 <= seconds <= 8):
        raise ValueError("Invalid target or duration")
    if not probe and not enabled():
        return
    import fcntl

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    # A private directory lock serializes probes and helpers without locking
    # any display device against the foreground application.
    directory = os.open(STATE, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid or info.st_mode & 0o077:
            raise Busy("Unsafe runtime directory")
        fcntl.flock(directory, fcntl.LOCK_NB | fcntl.LOCK_EX)
        stop_at = time.monotonic() + (1 if probe else 12)
        while not STOP:
            token = owner(app, via_go=via_go)
            if token and present(app, token, full=True, via_go=via_go):
                break
            if time.monotonic() >= stop_at:
                raise Busy("Foreground not verified")
            time.sleep(0.24)
        else:
            return
        prefs = _settings(UI / "pet.json") if probe else enabled()
        if prefs is None:
            return
        frames = artwork(prefs, _settings(UI / "overlay-position.json"))
        if not present(app, token):
            return
        fd = os.open(FB, os.O_CLOEXEC | os.O_RDWR | os.O_NOFOLLOW)
        try:
            st = os.fstat(fd)
            if not stat.S_ISCHR(st.st_mode) or (os.major(st.st_rdev), os.minor(st.st_rdev)) != (
                29,
                0,
            ):
                raise Busy("Unexpected graphics device")
            while not compatible(fd):
                if time.monotonic() >= stop_at or not present(app, token):
                    raise Busy("Unrecognized graphics mode")
                time.sleep(0.15)

            def allowed(full):
                return present(app, token, full, via_go=via_go) and (
                    not full or compatible(fd) and (probe or bool(enabled()))
                )

            with mmap.mmap(
                fd, LENGTH, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE
            ) as plane:
                with memoryview(plane).cast("I") as words:
                    display(words, frames, allowed, seconds, print if probe else None)
        finally:
            os.close(fd)
    finally:
        os.close(directory)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--probe", metavar="APP")
    action.add_argument("--follow", metavar="APP", help=argparse.SUPPRESS)
    parser.add_argument("--go", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--seconds", type=float, default=2)
    args = parser.parse_args()
    try:
        run(args.probe or args.follow, args.seconds if args.probe else None, via_go=args.go)
    except (Busy, OSError, ValueError, RuntimeError) as e:
        if args.probe:
            raise SystemExit(str(e))
        raise SystemExit(1)
