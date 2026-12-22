"""Board only. --check, --install, --verify or --remove the pinned v52 extensions.

Standalone, with no imports from the app or the staging project. Both --verify
and --remove work after the build directory has been removed. No service restart.
"""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
import tempfile
import time


APP = Path("/maixapp/apps/minicpm_go")
BUILD = Path(__file__).resolve().parents[1] / "build/voice52/extensions"
BACKUP = Path("/root/minicpm-go-rollback")
BOARD = Path("/run/pineadesk/state")
TOUCH = "/dev/input/event1"
FRONT = "/usr/local/libexec/pineadesk/frontend21"
DATA = Path("/var/lib/minicpm-go")
EXT = ".cpython-313-aarch64-linux-gnu.so"
VOICE = "3b0f1fe23d83af7c61b18ab7a21e9f885660e90d2b88c3aa66ab84e343a93f7f"
MANIFEST = "7ca56c46f185e4101d187e470f310b2465e56eba2760199662820a935376cd5c"
# These pins are independent of the uploaded manifest, including for rollback.
PINS = {
    "harness": (
        "4abbcf90364386dfca4f7f17717b9426fcb6241b83a49380e195e0d79e388885",
        "49114e6fff10f7037e010495c2337e56042d08f34cef190a8043b85ef7e45b7b",
    ),
    "live": (
        "ef3e9561b8797cfe96ba287317423d565dde8903628dfc8bbbb550620af7fa15",
        "73765a94d39afd1d3d479197948bd684d3daa1540df5dd14b2be7052c85eaa83",
    ),
    "protocol": (
        "992c2e016eaaa32d54e9d21b67604c08e0aa45a2328d087cf00116ab93236bbd",
        "769dc663775029ef21d399428dd10beabbdb28baee7650a0e991ce24354d6205",
    ),
    "panel": (
        "7d693f1b1894d4f5c08b915fdbd9227bc80a6eebc8c420c0955c0f4e5f4a7108",
        "149e84777b102cf2f7c48399cf18e7a44e8dc4b1ae62c77416535283582bf93d",
    ),
    "chat_ui": (
        "03d42839b7fe86dbd9eb1593e522686ea726550be50fef491b6d97b0765df343",
        "d43b61250cf8605d4306679a3abeaa699e9d219d2ea16fbdd3bb86fee1d4adcc",
    ),
}


def secure(path):
    st = path.lstat()
    assert not path.is_symlink() and path.resolve(strict=True) == path, path
    assert st.st_uid == 0 and not st.st_mode & 0o022, path
    return st


def pinned(path, digest, installed=False):
    st = secure(path)
    assert path.is_file() and st.st_nlink == 1 and st.st_size <= 2**21, path
    if installed:
        assert st.st_gid == 0 and st.st_mode & 0o7777 == 0o644, path
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest, "unexpected digest: " + str(path)
    return raw


def dependencies():
    assert sysconfig.get_config_var("EXT_SUFFIX") == EXT, "expected CPython 3.13 ARM64"
    pinned(APP / "libgo_voice52.so", VOICE)
    for n, (source, _) in PINS.items():
        pinned(APP / (n + ".py"), source)


def candidates():
    secure(BUILD)
    raw = pinned(BUILD / "manifest.json", MANIFEST)
    blobs, expected = {}, []
    for n, (source, binary) in PINS.items():
        filename = n + EXT
        blobs[n] = pinned(BUILD / filename, binary)
        expected.append(
            dict(name=n, file=filename, bytes=len(blobs[n]), sha256=binary, source_sha256=source)
        )
    assert json.loads(raw) == expected, "invalid extension manifest"
    return blobs


def installed():
    secure(APP)
    result = {}
    for n, (_, digest) in PINS.items():
        for suffix in (".abi3.so", ".so"):
            assert not os.path.lexists(APP / (n + suffix)), "unmanaged extension: " + n
        path = APP / (n + EXT)
        if os.path.lexists(path):
            result[n] = pinned(path, digest, True)
    return result


def home(fd, identity=None):
    import fcntl

    state = BOARD.read_text().strip()
    assert re.fullmatch(r"[1-9]\d* home", state), "desktop busy"
    proc = Path("/proc", state.split()[0])
    assert os.readlink(proc / "exe") == FRONT, "unexpected desktop"
    stamp = (state, (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19])
    assert not identity or stamp == identity, "desktop changed"
    assert not os.path.lexists("/tmp/run_app.txt"), "app switch pending"
    assert not os.path.lexists("/maixapp/modelbest/run/busy"), "media busy"
    # EVIOCGKEY, BTN_TOUCH. No input grab or injected events.
    keys = fcntl.ioctl(fd, 0x80604518, bytes(96))
    assert not keys[330 // 8] & (1 << (330 % 8)), "touch in progress"
    return stamp


def tasks_idle():
    import pwd

    for unit in ("minicpm-go-talk", "minicpm-go-gesture"):
        state = subprocess.check_output(
            ["systemctl", "show", unit + ".service", "-p", "ActiveState", "--value"],
            text=True,
            timeout=6,
        )
        assert state.strip() in ("inactive", "failed"), "background session active"
    user = pwd.getpwnam("minicpm-go")
    assert DATA.resolve(strict=True) == DATA and DATA.stat().st_uid == user.pw_uid
    assert not DATA.stat().st_mode & 0o077
    db = DATA / "go.db"
    assert db.is_file() and not db.is_symlink()
    # Only read existence, never task content. Use the service UID for WAL.
    probe = """import sqlite3, time
db = sqlite3.connect("file:go.db?mode=ro", uri=True, timeout=3)
row = db.execute("SELECT 1 FROM jobs WHERE state='running' OR "
                 "(state='queued' AND due<=?) OR "
                 "(verify IN (4,5) AND state IN ('paused','queued')) LIMIT 1",
                 (int(time.time())+60,)).fetchone()
db.close()
raise SystemExit(int(row is not None))"""
    rc = subprocess.run(
        [sys.executable, "-IB", "-c", probe],
        cwd=DATA,
        timeout=6,
        user=user.pw_uid,
        group=user.pw_gid,
        extra_groups=[],
        umask=0o077,
        env={"PATH": "/usr/bin:/bin"},
    ).returncode
    assert rc == 0, "pending/active task or database unavailable"


@contextmanager
def idle_guard():
    import fcntl

    with open(TOUCH, "rb", buffering=0) as touch:
        fd = touch.fileno()
        assert fcntl.ioctl(fd, 0x80804506, bytes(128)).split(b"\0")[0] == b"hyn_ts"
        identity = home(fd)

        def guard():
            home(fd, identity)

        for _ in range(13):
            guard()
            time.sleep(0.07)
        tasks_idle()
        guard()
        yield guard
        tasks_idle()
        guard()


def sync_app():
    fd = os.open(APP, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage(path, data):
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fchown(f.fileno(), 0, 0)
        os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())


def publish(src, dst):
    # A single same-filesystem rename. No window with two links after a crash.
    # Fail closed on a kernel/filesystem that lacks RENAME_NOREPLACE.
    import ctypes

    native = ctypes.CDLL(None, use_errno=True).renameat2
    native.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    if native(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(dst))


def change(before, after):
    # A known partial set after power loss can always be removed, without
    # the original build files. Unknown binaries are never overwritten.
    assert not before or not after
    data = before or after
    touched = []
    with tempfile.TemporaryDirectory(prefix=".ext52-", dir=APP) as tmp:
        folder = Path(tmp)
        for n, raw in data.items():
            stage(folder / n, raw)
            pinned(folder / n, PINS[n][1], True)
        try:
            with idle_guard() as guard:
                assert installed() == before, "extensions changed"
                if after:
                    dependencies()
                for n in data:
                    path = APP / (n + EXT)
                    if before:
                        pinned(path, PINS[n][1], True)
                    guard()
                    if before:
                        publish(path, folder / (n + ".removed"))
                    else:
                        publish(folder / n, path)
                    touched.append(n)
                sync_app()
                assert installed() == after
                if after:
                    dependencies()
        except BaseException:
            for n in reversed(touched):
                path = APP / (n + EXT)
                if before:
                    publish(folder / n, path)
                else:
                    pinned(path, PINS[n][1], True)
                    path.unlink()
            sync_app()
            assert installed() == before, "rollback incomplete"
            raise


def run(mode):
    before = installed()
    if mode == "--remove":
        if before:
            change(before, {})
        print("v52 extensions removed", len(before))
        return
    dependencies()
    if mode == "--verify":
        assert before.keys() == PINS.keys(), "missing extensions"
        print("verified 5 live v52 extensions and matching sources")
        return
    wanted = candidates()
    assert not before or before == wanted, "incomplete set: use --remove"
    if mode == "--install" and not before:
        change(before, wanted)
    print(mode, "verified 5 v52 extensions", flush=True)


def main(args):
    import fcntl

    if (
        not __debug__
        or os.geteuid()
        or len(args) != 1
        or args[0] not in ("--check", "--install", "--verify", "--remove")
    ):
        raise SystemExit("requires root without -O: --check | --install | --verify | --remove")
    os.umask(0o077)
    # A first-time install does not need a deployed app or rollback directory.
    if args[0] == "--remove" and (
        not os.path.lexists(APP) or (not os.path.lexists(BACKUP) and not installed())
    ):
        print("no extensions active")
        return
    secure(BACKUP)
    lock = BACKUP / ".release52.lock"
    with os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as f:
        assert secure(lock).st_nlink == 1 and lock.is_file()
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args[0])


if __name__ == "__main__":
    main(sys.argv[1:])
