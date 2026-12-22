"""Real Rust dashboard + Linux counters + loopback peer; synthetic QR only."""

import sys, time, socket, threading, json, http.server, http.client
from types import SimpleNamespace as NS
from pathlib import Path


def require(ok):
    if not ok:
        raise RuntimeError("Monitor integration check failed")


def run(root):
    sys.path.insert(0, str(root / "sdk"))
    import pinea_runtime

    require(pinea_runtime.ROOT == root and "maix" not in sys.modules)

    def guard(event, args):
        if event in ("socket.bind", "socket.connect"):
            require(args[1][0] == "127.0.0.1")

    sys.addaudithook(guard)
    sys.modules["maix"] = NS(
        camera=NS(
            Camera=lambda *a: NS(
                read=lambda **kw: NS(
                    find_qrcodes=lambda: [NS(payload=lambda: "http://10.9.8.7:9876")]
                ),
                close=lambda: None,
            )
        ),
        image=NS(Format=NS(FMT_RGB888=1)),
    )

    class Peer(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            if self.path != "/" or self.client_address[0] != "127.0.0.1":
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    dict(
                        cpu={"usage": [20, 21, 22, 23, 24]},
                        mem={"used": 2048, "total": 4096},
                        temp={"cpu": [46.7]},
                        net={"example": {"speed_rx": 4096, "speed_tx": 0}},
                    )
                ).encode()
            )

    class Local(http.server.HTTPServer):
        def server_bind(self):
            import socketserver

            socketserver.TCPServer.server_bind(self)

        def verify_request(self, req, addr):
            return addr[0] == "127.0.0.1"

    with Local(("127.0.0.1", 0), Peer) as server:
        require(server.socket.getsockname() == server.server_address)
        t = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        ctor = http.client.HTTPConnection

        def redirect(host, port, *args, **kwargs):
            require((host, port) == ("10.9.8.7", 9876))
            return ctor(*server.server_address, *args, **kwargs)

        http.client.HTTPConnection = redirect
        t.start()
        try:
            with pinea_runtime.Application("desktop_monitor") as ui:

                def sample(name):
                    stop = time.monotonic() + 4
                    while time.monotonic() < stop:
                        item = ui.poll()
                        if ui.dirty:
                            require(len(ui.frame()) == 921600)
                        require(not ui.errors)
                        if item and item[0] == name:
                            return item[1]
                        time.sleep(0.015)
                    raise RuntimeError("Monitor sample timeout")

                def tap(x, y):
                    ui.event(1, x, y)
                    require(len(ui.frame()) == 921600 and not ui.errors)

                require(len(sample("metrics").split()) >= 9)
                tap(285, 127)
                ui.event(4)
                require(not ui.result)
                tap(490, 44)
                tap(275, 218)
                sample("target")
                require(ui.adapter.cam is None and ui.adapter.thread is None)
                tap(155, 405)
                require(sample("metrics").split()[:7] == "2048 4096 0 0 4096 0 467".split())
                ui.event(4)
                require(ui.result == "home")
            require(ui.adapter.connection is None)
        finally:
            http.client.HTTPConnection = ctor
            server.shutdown()
            t.join(1)
    print("PASS installed dashboard /proc + synthetic QR + loopback POST + home")


if __name__ == "__main__":
    if sys.argv[1:2] != ["--loopback"] or len(sys.argv) != 3:
        raise SystemExit(2)
    run(Path(sys.argv[2]).resolve(strict=True))
