"""Private local adapter for the Rust model window, started on first device use."""

import os
from pathlib import Path
import socket
import struct
import sys


LIMIT = 262144


def handle(adapter, packet):
    if packet == b"P":
        response = adapter.read()
    elif packet.startswith(b"A"):
        response = adapter.request("ai", packet[1:].decode())
    elif packet.startswith(b"M") and len(packet) > 5:
        width, height = struct.unpack("!HH", packet[1:5])
        key = packet[5:].decode()
        if key not in ("@picture", "@camera") or not (0 < width <= 640 and 0 < height <= 480):
            raise ValueError("Unexpected media request")
        result = adapter.media(key, width, height)
        if result is None:
            return b""
        w, h, data = result
        if not (0 < w <= width and 0 < h <= height) or len(data) != w * h * 3:
            raise ValueError("Bad media shape")
        return struct.pack("!HH", w, h) + data
    else:
        raise ValueError("Unknown model adapter command")
    if response is None:
        return b""
    body = "\n".join(response).encode()
    if len(body) > LIMIT:
        raise ValueError("Oversized response")
    return body


def serve(link, adapter):
    try:
        while True:
            header = link.recv(4, socket.MSG_WAITALL)
            if not header:
                return
            (size,) = struct.unpack("!I", header)
            if not 1 <= size <= LIMIT:
                raise ValueError("Invalid model request length")
            packet = link.recv(size, socket.MSG_WAITALL)
            if len(packet) != size:
                return
            response = handle(adapter, packet)
            link.sendall(struct.pack("!I", len(response)))
            if response:
                link.sendall(response)
    finally:
        adapter.close()


def main(name):
    # Keep the controller off standard input and out of descendants.
    link = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    with link, open(os.devnull, "rb") as null:
        os.dup2(null.fileno(), 0)
        sdk = Path(__file__).resolve().parent
        sys.path.insert(0, str(sdk))
        from maix import comm, key

        comm.rm_default_comm_listener()
        key.rm_default_listener()
        from pinea_runtime import DRIVERS, _driver

        if DRIVERS[name] != ("model", "ModelAdapter"):
            raise ValueError("Not a model page")
        serve(link, _driver(name, None))


if __name__ == "__main__":
    main(sys.argv[1])
