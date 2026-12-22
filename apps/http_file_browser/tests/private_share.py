"""Full ARM64 SDK test. Private mount namespace. Strict loopback even without a private netns.

Run under maintenance. Only the isolated child can import the installed app or
listen on a socket. No access to user files and no outside client connectivity.
"""

from pathlib import Path
import os
import sys
import subprocess
import tempfile


def require(value):
    if not value:
        raise RuntimeError("Private share check failed")


def inner(root, scratch, loopback):
    for k in ('mnt',) if loopback else ('mnt', 'net'):
        require(os.readlink(f"/proc/self/ns/{k}") != os.readlink(f"/proc/1/ns/{k}"))
    require(
        scratch.resolve(strict=True) == scratch
        and scratch.parent == Path("/run")
        and scratch.name.startswith("share-qa-")
        and scratch.stat().st_mode & 0o077 == 0
    )
    require(not any(scratch.iterdir()))
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        require("shared:" not in line.split(" - ")[0])
    import socket, fcntl, struct

    if not loopback:
        require([iface for _, iface in socket.if_nameindex()] == ["lo"])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            old = fcntl.ioctl(s.fileno(), 0x8913, struct.pack("16sH22x", b"lo", 0))
            flags = struct.unpack_from("H", old, 16)[0]
            fcntl.ioctl(s.fileno(), 0x8914, struct.pack("16sH22x", b"lo", flags | 1))
    share = Path("/maixapp/share/picture")
    require(share.resolve(strict=True) == share and share.is_dir())
    subprocess.run(["mount", "--bind", str(scratch), str(share)], check=True, timeout=4)
    require(share.samefile(scratch))
    data = b"Pinea CAM private loopback test\n" * 512
    (scratch / "note.txt").write_bytes(data)
    (scratch / "hidden-link").symlink_to(scratch / "note.txt")
    (scratch / ".test").write_bytes(b"x")
    import http.client, hashlib

    sys.path.insert(0, str(root / "sdk"))
    import pinea_runtime

    require(root == pinea_runtime.ROOT)
    # Fail BEFORE bind() on any address other than 127.0.0.1. Refuse
    # external requests even on systems with unusual local forwarding rules.
    import socketserver

    original_bind = socket.socket.bind

    def restricted(sock, addr):
        require(sock.family == socket.AF_INET and addr == ("127.0.0.1", 8001))
        result = original_bind(sock, addr)
        require(sock.getsockname() == addr)
        return result

    socket.socket.bind = restricted
    socketserver.BaseServer.verify_request = lambda server, conn, addr: addr[0] == "127.0.0.1"
    with pinea_runtime.Application("http_file_browser") as ui:
        app = ui.adapter
        require(app.server is None)
        # The production interface selector correctly excludes loopback. Expose
        # only this private loopback instead of joining an actual USB/Wi-Fi LAN.
        type(app).request.__globals__["_interfaces"] = lambda: [("usb-fixture", "127.0.0.1")]
        request = app.request
        pin = None

        def bridge(k, v):
            nonlocal pin
            reply = request(k, v)
            if reply and reply[0] == "sharing" and reply[1].startswith("on "):
                pin = reply[1].split()[-1]
            return reply

        app.request = bridge

        def render():
            ui.poll()
            require(len(ui.frame()) == 921600 and not ui.errors and ui.labels > 0)

        def tap(x, y, op=1):
            ui.event(op, x, y)
            render()

        render()
        require(app.addresses == [("usb-fixture", "127.0.0.1")])
        tap(326, 216)
        tap(470, 312)
        tap(475, 420)
        tap(475, 420)
        require(not pin and not app.server)
        tap(475, 420, 2)
        require(pin and app.server)
        server = app.server
        endpoint = server.server_address
        require(endpoint == ("127.0.0.1", 8001) and server.socket.getsockname() == endpoint)
        require(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1)
        jar = {}

        def get(path, method="GET", body=None, **extra):
            con = http.client.HTTPConnection(*endpoint, timeout=2)
            try:
                con.request(method, path, body, {**jar, **extra})
                r = con.getresponse()
                return r.status, r.read(), r.getheader("Set-Cookie")
            finally:
                con.close()

        require(get("/note.txt")[0] == 401)
        code, _, cookie = get("/login", "POST", "pin=" + pin)
        require(code == 303)
        jar["Cookie"] = cookie.split(";")[0]
        pin = cookie = None
        require(b"/note.txt" in get("/")[1])
        require(get("/note.txt?view")[:2] == (200, data))
        require(get("/note.txt?download", Range="bytes=5-50")[:2] == (206, data[5:51]))
        require(hashlib.sha256(data).hexdigest().encode() in get("/note.txt?hash")[1])
        for p in ("/%2e%2e/note.txt", "/.test", "/hidden-link"):
            require(get(p)[0] == 404)
        tap(340, 418)
        require(not app.server and not server.worker.is_alive())
        jar.clear()
        with socket.socket() as check:
            check.settimeout(0.25)
            require(check.connect_ex(endpoint) != 0)
        ui.event(4)
        require(ui.result == "home" and not ui.errors)
    print(
        "PASS installed share · private loopback · login preview range SHA256 bounds shutdown home"
    )


def main():
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--isolated", action="store_true")
    p.add_argument("--inside", type=Path)
    p.add_argument(
        "--loopback", action="store_true", help="mount namespace with guarded 127.0.0.1 only"
    )
    args = p.parse_args()
    if args.inside:
        inner(args.root.resolve(strict=True), args.inside, args.loopback)
        return
    if not args.isolated or not __debug__:
        raise SystemExit(2)
    with tempfile.TemporaryDirectory(prefix="share-qa-", dir="/run") as scratch:
        subprocess.run(
            [
                "unshare",
                *([] if args.loopback else ["-n"]),
                "-m",
                "--propagation",
                "private",
                sys.executable,
                "-I",
                "-B",
                __file__,
                "--root",
                str(args.root),
                "--inside",
                scratch,
                *(["--loopback"] if args.loopback else []),
            ],
            check=True,
            timeout=25,
        )
    require(not Path(scratch).exists())


if __name__ == "__main__":
    main()
