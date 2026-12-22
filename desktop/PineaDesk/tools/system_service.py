"""System-level desktop session, with a fixed launcher admission and no network listener."""

import os
from pathlib import Path
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
import select

ROOT = Path("/run/pineadesk")
APP = Path("/maixapp/apps/pinea_desk")
EXEC = Path("/usr/local/libexec/pineadesk/request")
DAEMON = "/maixapp/apps/launcher/launcher_daemon"
SOCK = ROOT / "session.sock"
sys.path.insert(0, str(APP))
from system_bar import publish
from exclusive_flag import ExclusiveFlag


def admit(peer):
    try:
        pid, uid, _ = struct.unpack(
            "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        proc = Path("/proc") / str(pid)
        if uid or os.readlink(proc / "exe") != str(EXEC):
            return False
        parent = (proc / "stat").read_text().rsplit(") ", 1)[1].split()[1]
        return (
            os.readlink("/proc/" + parent + "/exe") == DAEMON
            and (ROOT / "inflight").is_file()
            and not (ROOT / "stock").exists()
        )
    except (OSError, IndexError, ValueError):
        return False


def main():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    st = ROOT.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid or st.st_mode & 0o077:
        raise RuntimeError("Unsafe runtime")
    if SOCK.exists():
        st = SOCK.lstat()
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid:
            raise RuntimeError("Unexpected socket")
        SOCK.unlink()
    active = peer = pidfd = None
    flag = ExclusiveFlag()
    stop = False

    def shutdown(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(SOCK))
        SOCK.chmod(0o600)
        listener.listen(3)
        due = 0.0
        try:
            while not stop:
                if active is not None and active.poll() is not None:
                    if pidfd is not None:
                        os.close(pidfd)
                        pidfd = None
                    if peer is not None:
                        try:
                            peer.sendall(b"K" if active.returncode == 0 else b"E")
                        except OSError:
                            pass
                        peer.close()
                    active = peer = None
                now = time.monotonic()
                if now >= due:
                    due = now + 0.5
                    try:
                        publish()
                        flag.tick(active is None)
                    except Exception as exc:
                        flag.close()
                        if not getattr(main, "reported", False):
                            print("Activity unavailable", type(exc).__name__, flush=True)
                            main.reported = True
                fds = [listener]
                if peer is not None:
                    fds.append(peer)
                if active is not None and pidfd is not None:
                    fds.append(pidfd)
                ready = select.select(
                    fds,
                    [],
                    [],
                    max(0, min(0.1 if active and pidfd is None else 0.5, due - time.monotonic())),
                )[0]
                if active is not None and pidfd is not None and pidfd in ready:
                    os.close(pidfd)
                    pidfd = None
                if peer is not None and peer in ready:
                    try:
                        cmd = peer.recv(8)
                    except OSError:
                        cmd = b""
                    if not cmd or b"X" in cmd:
                        active.send_signal(signal.SIGINT)
                    if not cmd:
                        peer.close()
                        peer = None
                if listener in ready:
                    contact, _ = listener.accept()
                    if active is not None or not admit(contact):
                        contact.close()
                        continue
                    flag.close()
                    peer = contact
                    active = subprocess.Popen(
                        ["/usr/local/bin/python3", "-I", "-B", str(APP / "main.py"), "--session"],
                        cwd="/",
                        umask=0o022,
                        start_new_session=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env={k: os.environ[k] for k in ("LANG", "PATH", "LD_LIBRARY_PATH")},
                    )
                    try:
                        pidfd = os.pidfd_open(active.pid)
                    except (OSError, AttributeError):
                        pidfd = None
        finally:
            SOCK.unlink(missing_ok=True)
            flag.close()
            if active and active.poll() is None:
                active.send_signal(signal.SIGINT)
                try:
                    active.wait(5)
                except subprocess.TimeoutExpired:
                    active.terminate()
            if peer:
                peer.close()


if __name__ == "__main__":
    main()
