"""Board IPC. A lease holds no frames, only a connected local socket."""

import errno
import socket
import sys

_SOCKET_DIR = "/run"
_ENDPOINT = {"camera": "camera", "npu": "camera", "microphone": "audio", "speaker": "audio"}


def release(leases):
    for stream in reversed(leases or ()):
        # The broker drops the claim before closing its end. Wait for that EOF
        # to avoid racing a resolution change or immediate app-to-app handoff.
        try:
            stream.shutdown(socket.SHUT_WR)
            stream.settimeout(0.1)
            stream.recv(1)
        except OSError:
            pass
        finally:
            stream.close()


def acquire(*resources):
    """Acquire all or roll back. A missing socket means pre-service firmware."""
    if not resources or any(name not in _ENDPOINT for name in resources):
        raise ValueError("unknown media resource")
    held = []
    if sys.platform != "linux" or not hasattr(socket, "AF_UNIX"):
        return held
    try:
        for endpoint in sorted({_ENDPOINT[name] for name in resources}):
            kinds = sorted({name for name in resources if _ENDPOINT[name] == endpoint})
            stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            held.append(stream)
            stream.settimeout(0.4)
            try:
                stream.connect(_SOCKET_DIR + "/pinea-" + endpoint + ".sock")
            except FileNotFoundError:
                held.pop().close()
                continue
            stream.sendall(("HOLD " + ",".join(kinds) + "\n").encode("ascii"))
            # A queued request may have to start the systemd service first.
            # Wait for this same reply, never replay a claim or retry EBUSY.
            stream.settimeout(1.5)
            reply = stream.recv(1)
            if reply == b"B":
                raise OSError(errno.EBUSY, endpoint + " busy")
            if reply != b"Y":
                raise OSError(errno.EIO, endpoint + " unavailable")
        return held
    except BaseException:
        release(held)
        raise
