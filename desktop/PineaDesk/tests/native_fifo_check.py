"""On-device checks. Only write synthetic contacts to a named private FIFO.

--sdk binds a throwaway FIFO for the public MaixPy TouchScreen implementation.
--empty-album additionally exercises the release C++ input bridge, with the
stock photo viewer in an isolated namespace containing no user media.
Neither path opens an input device for writing or starts a camera.
"""

from contextlib import contextmanager
from pathlib import Path
import ctypes
import fcntl
import os
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time

BASE = Path(__file__).resolve().parents[1]
RUNTIME = Path("/run/pineadesk")
DEVICE = Path("/dev/input/event1")
UNSHARE = ["/usr/bin/unshare", "--mount", "--propagation", "private", "--"]
ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LD_LIBRARY_PATH": "/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib",
}
EVENT = struct.Struct("@llHHi")


def require(condition, error):
    if not condition:
        raise RuntimeError(error)


def check_fifo(fd, path):
    st = os.fstat(fd)
    require(stat.S_ISFIFO(st.st_mode) and os.path.samestat(st, path.stat()), "not the private FIFO")


@contextmanager
def channel():
    st = RUNTIME.lstat()
    require(
        stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o077, "unsafe runtime"
    )
    original = DEVICE.lstat()
    require(stat.S_ISCHR(original.st_mode), "unexpected input")
    with tempfile.TemporaryDirectory(prefix="native-input-", dir=RUNTIME) as folder:
        path = Path(folder) / "events"
        os.mkfifo(path, 0o600)
        fd = os.open(path, os.O_NONBLOCK | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
        try:
            check_fifo(fd, path)
            yield fd
        finally:
            os.close(fd)
            require(os.path.samestat(original, DEVICE.lstat()), "host input changed")


def write_sample(fd, x, y, down):
    require(0 <= x < 640 and 0 <= y < 480, "invalid coordinate")
    require(stat.S_ISFIFO(os.fstat(fd).st_mode), "refusing a non-FIFO")
    # No EVIOCGABS on a FIFO. SDK fallback max=368, so raw X is a
    # signed 32-bit number. Do not clip or rescale values below zero.
    payload = b"".join(
        EVENT.pack(0, 0, *event)
        for event in ((3, 53, 367 - y), (3, 54, x), (1, 330, int(down)), (0, 0, 0))
    )
    require(os.write(fd, payload) == len(payload), "partial event")


def sdk_child(fd):
    require(
        not os.path.samefile("/proc/self/ns/mnt", "/proc/1/ns/mnt")
        and not os.path.samefile("/proc/self/ns/mnt", f"/proc/{os.getppid()}/ns/mnt")
        and " shared:" not in Path("/proc/self/mountinfo").read_text(),
        "private namespace required",
    )
    path = Path(os.readlink(f"/proc/self/fd/{fd}"))
    require(
        path.name == "events"
        and path.parent.parent == RUNTIME
        and path.parent.name.startswith("native-input-")
        and path.resolve() == path,
        "unexpected FIFO",
    )
    check_fifo(fd, path)
    mount = ctypes.CDLL(None, use_errno=True).mount
    mount.argtypes = [
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_ulong,
        ctypes.c_char_p,
    ]
    mount.restype = ctypes.c_int
    for dev in [Path("/dev/ttyS4"), *Path("/dev/input").glob("event*")]:
        require(
            stat.S_ISCHR(dev.lstat().st_mode)
            and not mount(
                os.fsencode(path) if dev == DEVICE else b"/dev/null",
                os.fsencode(dev),
                None,
                4096,
                None,
            ),
            "input isolation failed",
        )
    check_fifo(fd, DEVICE)
    from maix import touchscreen, comm, key

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    touch = touchscreen.TouchScreen()
    n = 0
    try:
        for x in (0, 1, 32, 320, 551, 552, 638, 639):
            for y in (0, 1, 24, 240, 367, 368, 478, 479):
                for down in (1, 0):
                    write_sample(fd, x, y, down)
                    require(touch.available(100), "FIFO unreadable by SDK")
                    result = list(touch.read())
                    require(
                        result == [x, y, down],
                        f"synthetic SDK mapping failed at {x},{y} got {result}",
                    )
                    n += 1
    finally:
        touch.close()
    print("SDK private FIFO PASS", n, "press/lift samples across 640x480", flush=True)


def empty_album(fd):
    sys.path.insert(0, str(BASE / "app"))
    import settings_surface as surface

    require(surface.STAGED and surface.compatible("photos"), "verified staging tree required")
    frame = os.memfd_create("test-no-media", os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
    try:
        os.ftruncate(frame, 640 * 480 * 4)
        fcntl.fcntl(
            frame, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
        )
        link, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with link, peer:
            cmd = UNSHARE + [
                str(surface.PREPARE),
                "offline",
                str(frame),
                str(peer.fileno()),
                "photos",
                surface.PROFILES["photos"][1],
                str(fd),
            ]
            proc = subprocess.Popen(
                cmd,
                env=ENV,
                pass_fds=(frame, peer.fileno(), fd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            peer.close()
            try:
                link.settimeout(0.03)
                start = time.monotonic()
                first = press = ended = None
                released = False
                frames = 0
                while time.monotonic() - start < 9:
                    now = time.monotonic()
                    if first and not press and now - first > 1.3:
                        check_fifo(fd, Path(f"/proc/{proc.pid}/root/dev/input/event1"))
                        write_sample(fd, 32, 24, True)
                        press = now
                    if press and not released and now - press > 0.14:
                        write_sample(fd, 32, 24, False)
                        released = True
                    try:
                        op = link.recv(4)
                    except socket.timeout:
                        continue
                    if op in (b"", b"E"):
                        ended = time.monotonic()
                        break
                    require(op in (b"I", b"R"), "unexpected frame protocol")
                    if op == b"R":
                        first = first or now
                        frames += 1
                    link.sendall(b"K")
                rc = proc.wait(timeout=2)
                # Some versions close on the down event, before we can send
                # the lift. The parent keeps the FIFO open, so check the child
                # actually drained the contact rather than accepting any exit.
                (unread,) = struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, bytes(4)))
                latency = ended - press if press and ended else None
                require(
                    frames
                    and rc == 0
                    and latency is not None
                    and 0 <= latency <= 2
                    and 0 <= unread <= (4 * EVENT.size if released else 0),
                    f"isolated viewer rc={rc}, frames={frames}, press_to_end={latency}, "
                    f"lift_sent={released}, unread={unread}",
                )
                print(
                    "Release native FIFO PASS, isolated empty album closed, frames",
                    frames,
                    "press_to_end_ms",
                    round(latency * 1000),
                    "lift_sent",
                    released,
                )
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
    finally:
        os.close(frame)


def main():
    require(os.geteuid() == 0 and sys.platform == "linux" and EVENT.size == 24, "board test only")
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--private-sdk":
        sdk_child(int(args[1]))
    elif args == ["--sdk"]:
        with channel() as fd:
            cmd = UNSHARE + [
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                "--private-sdk",
                str(fd),
            ]
            subprocess.run(cmd, env=ENV, pass_fds=(fd,), timeout=18, check=True)
    elif args == ["--empty-album"]:
        with channel() as fd:
            empty_album(fd)
    else:
        raise SystemExit("Use --sdk or --empty-album")


if __name__ == "__main__":
    main()
