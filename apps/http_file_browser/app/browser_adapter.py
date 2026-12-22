"""Read-only, isolated file sharing. One local interface, one folder, one session."""

import os
import socket
import threading
import time
from pathlib import Path


def _interfaces():
    import ipaddress
    import psutil

    nets = [ipaddress.ip_network(x) for x in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
    out = []
    for dev, items in psutil.net_if_addrs().items():
        if not dev.startswith(("usb", "rndis", "ncm", "eth", "wlan", "en", "wl")):
            continue
        for addr in items:
            if addr.family == socket.AF_INET and any(
                ipaddress.ip_address(addr.address) in net for net in nets
            ):
                out.append((dev, addr.address))
    return sorted(out, key=lambda p: not p[0].startswith(("usb", "rndis", "ncm")))[:8]


def _bounds(value, size):
    import re

    if not value:
        return 0, size
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", value)
    if not match or not any(match.groups()):
        raise ValueError()
    a, b = match.groups()
    start = int(a) if a else max(0, size - int(b))
    end = min(int(b) + 1, size) if a and b else size
    if start >= end:
        raise ValueError()
    return start, end


def _file(root, parts):
    """Walk by directory fd on Linux. Never follow symbolic links."""
    import stat

    if len(parts) > 10 or any(
        not p
        or not p.isprintable()
        or len(p) > 255
        or p.startswith(".")
        or "\\" in p
        or "/" in p
        or ":" in p
        for p in parts
    ):
        raise ValueError()
    if os.name == "posix":
        fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            for name in parts:
                nxt = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = nxt
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                return None, _listing(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError()
            raw = os.fdopen(fd, "rb")
            fd = None
            return raw, info.st_size
        finally:
            if fd is not None:
                os.close(fd)
    p = root.joinpath(*parts)
    if p.resolve(strict=True) != p:
        raise ValueError()
    if p.is_dir():
        return None, _listing(p)
    if not p.is_file() or p.stat().st_nlink != 1:
        raise ValueError()
    return p.open("rb"), p.stat().st_size


def _listing(path):
    out = []
    with os.scandir(path) as entries:
        for entry in entries:
            if len(out) >= 4096:
                raise OverflowError()
            if (
                entry.name.startswith(".")
                or not entry.name.isprintable()
                or any(x in entry.name for x in ("\\", ":"))
            ):
                continue
            if entry.is_symlink():
                continue
            folder = entry.is_dir(follow_symlinks=False)
            if folder or entry.is_file(follow_symlinks=False):
                out.append((folder, entry.name))
    return sorted(out, key=lambda t: (not t[0], t[1].casefold()))


def serve(host, port, root):
    import http.server, socketserver, secrets, hashlib, html, urllib.parse as url
    from http.cookies import SimpleCookie

    root = Path(root)
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError()
    pin = f"{secrets.randbelow(100000000):08d}"
    cookie = secrets.token_hex(24)
    mime = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "bmp": "image/bmp",
        "webp": "image/webp",
        "mp4": "video/mp4",
        "webm": "video/webm",
        "mp3": "audio/mpeg",
        "wav": "audio/wav",
        "txt": "text/plain; charset=utf-8",
        "md": "text/plain; charset=utf-8",
    }

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        request_queue_size = 6
        block_on_close = False
        allow_reuse_address = False

        def server_bind(self):
            socketserver.TCPServer.server_bind(self)
            self.server_port = self.server_address[1]

        def process_request(self, conn, addr):
            with self.lock:
                if self.done.is_set() or len(self.active) >= 5:
                    self.shutdown_request(conn)
                    return
                self.active.add(conn)
            conn.settimeout(4)
            super().process_request(conn, addr)

        def process_request_thread(self, conn, addr):
            try:
                super().process_request_thread(conn, addr)
            finally:
                with self.lock:
                    self.active.discard(conn)

        def handle_error(self, *args):
            pass

        def finish(self):
            self.done.set()
            with self.lock:
                for client in self.active:
                    try:
                        client.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            self.shutdown()
            self.server_close()
            self.worker.join(0.3)

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "Pinea"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, status, kind, n, headers=()):
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; media-src 'self'; form-action 'self'; frame-ancestors 'none'",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(n))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()

        def _html(self, body, status=200, headers=()):
            data = (
                '<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
                '<title>松果 · 文件共享</title><style>body{margin:4vh auto;max-width:900px;padding:0 16px;background:#0c2634;color:#def2f5;font:17px/1.6 system-ui}h1{font-size:26px}a{color:#acf4dc;text-decoration:none}section{display:flex;gap:15px;padding:14px 8px;border-bottom:1px solid #245060;flex-wrap:wrap}b{flex:1;min-width:10em;overflow-wrap:anywhere}input,button{padding:.8em;font:inherit;border-radius:14px;border:0;margin:4px 0;width:min(250px,80vw);box-sizing:border-box}button{background:#acf4dc;color:#0a2937}small{color:#a2c8d6}</style><h1>松果 CAM　<small>只读文件共享</small></h1>'
                + body
                + '</html>'
            ).encode()
            self._send(status, "text/html; charset=utf-8", len(data), headers)
            if self.command != "HEAD":
                self.wfile.write(data)

        def _host(self):
            return self.headers.get("Host") == f"{host}:{self.server.server_port}"

        def do_POST(self):
            if not self._host() or self.path != "/login" or self.headers.get("Transfer-Encoding"):
                return self._html("无效请求", 400)
            n = self.headers.get("Content-Length", "")
            if not n.isascii() or not n.isdigit() or len(n) > 2 or int(n) != 12:
                return self._html("无效请求", 400)
            with self.server.lock:
                now = time.monotonic()
                self.server.fail = [t for t in self.server.fail if now - t < 60]
                if len(self.server.fail) >= 8:
                    return self._html("请稍候重试", 429)
                self.server.fail.append(now)
            if not secrets.compare_digest(self.rfile.read(int(n)), ("pin=" + pin).encode()):
                return self._html('<a href="/">配对码无效，返回重试</a>', 403)
            self._html(
                "",
                303,
                [
                    ("Location", "/"),
                    ("Set-Cookie", "pcam=" + cookie + "; Path=/; HttpOnly; SameSite=Strict"),
                ],
            )

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host():
                return self._html("无效请求", 400)
            try:
                creds = SimpleCookie(self.headers.get("Cookie", ""))
                valid = "pcam" in creds and secrets.compare_digest(creds["pcam"].value, cookie)
            except Exception:
                valid = False
            if not valid:
                return self._html(
                    '<p>输入设备屏幕上的八位配对码</p><form action="/login" method=post><input inputmode=numeric name=pin required pattern="[0-9]{8}" maxlength=8 autocomplete=off><br><button>查看文件</button></form>',
                    401,
                )
            try:
                if not self.path.startswith("/") or len(self.path) > 4096:
                    raise ValueError()
                path, _, action = self.path.partition("?")
                parts = [url.unquote(s, errors="strict") for s in path.split("/") if s]
                file, size = _file(root, parts)
            except OverflowError:
                return self._html("目录过大，请整理后重试", 413)
            except (OSError, ValueError):
                return self._html("条目不可用", 404)
            if file is None:
                link = lambda pp: "/" + "/".join(url.quote(p, safe="") for p in pp)
                title = html.escape("/".join(parts)) or "共享目录"
                lines = [f"<p>{title}</p>"]
                if parts:
                    lines.append(f'<a href="{link(parts[:-1])}">‹ 返回上一级</a>')
                for folder, name in size:
                    href = link(parts + [name])
                    safe = html.escape(name)
                    if folder:
                        lines.append(f'<section><a href="{href}">▸　{safe}</a></section>')
                    else:
                        ext = name.rsplit(".", 1)[-1].lower()
                        preview = f'<a href="{href}?view">预览</a>' if ext in mime else ""
                        lines.append(
                            f'<section><b>{safe}</b>{preview}<a href="{href}?download">下载</a><a href="{href}?hash">SHA256</a></section>'
                        )
                if not size:
                    lines.append("<p>暂无可共享文件</p>")
                return self._html("".join(lines))
            with file:
                if action == "hash":
                    digest = hashlib.sha256()
                    while not self.server.done.is_set():
                        block = file.read(262144)
                        if not block:
                            return self._html(
                                "<b>SHA256</b><p style='overflow-wrap:anywhere'>"
                                + digest.hexdigest()
                                + "</p><a href='/'>返回</a>"
                            )
                        digest.update(block)
                    return
                kind = mime.get(parts[-1].rsplit(".", 1)[-1].lower()) if action == "view" else None
                headers = [("Accept-Ranges", "bytes")]
                if kind is None:
                    headers.append(
                        (
                            "Content-Disposition",
                            "attachment; filename*=UTF-8''" + url.quote(parts[-1], safe=""),
                        )
                    )
                span = self.headers.get("Range")
                try:
                    a, b = _bounds(span, size)
                except ValueError:
                    return self._send(416, "text/plain", 0, [("Content-Range", f"bytes */{size}")])
                if span:
                    headers.append(("Content-Range", f"bytes {a}-{b - 1}/{size}"))
                self._send(206 if span else 200, kind or "application/octet-stream", b - a, headers)
                if self.command == "HEAD":
                    return
                file.seek(a)
                while a < b and not self.server.done.is_set():
                    block = file.read(min(262144, b - a))
                    if not block:
                        break
                    self.wfile.write(block)
                    a += len(block)
                    with self.server.lock:
                        self.server.total += len(block)

    server = Server((host, port), Handler)
    server.active = set()
    server.fail = []
    server.total = 0
    server.done = threading.Event()
    server.lock = threading.Lock()
    server.worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
    try:
        server.worker.start()
    except Exception:
        server.server_close()
        raise
    return server, pin


class BrowserAdapter:
    def __init__(self):
        self.server = None
        self.addresses = []
        self.due = 0

    def request(self, key, value):
        if key != "share":
            return
        if value == "stop":
            self.close()
            return "sharing", "off"
        if self.server:
            return
        if value == "addresses":
            try:
                self.addresses = _interfaces()
            except Exception:
                self.addresses = []
            return "addresses", "\n".join(f"{s}   {ip}" for s, ip in self.addresses)
        try:
            n, d, p = map(int, value.split())
            if not 0 <= n < len(self.addresses) or not 0 <= d <= 2 or not 8000 <= p <= 8009:
                raise ValueError()
            device, host = self.addresses[n]
            if (device, host) not in _interfaces():
                return "sharing", "network"
            root = Path("/maixapp/share") / ("transfer", "picture", "video")[d]
            if d == 0 and root.parent.resolve(strict=True) == root.parent:
                root.mkdir(mode=0o700, exist_ok=True)
            self.server, pin = serve(host, p, root)
            self.until = time.monotonic() + 900
            self.due = 0
            return "sharing", f"on http://{host}:{p} {pin}"
        except Exception:
            self.close()
            return "sharing", "error"

    def read(self):
        if not self.server:
            return
        now = time.monotonic()
        if now >= self.until or not self.server.worker.is_alive():
            self.close()
            return "sharing", "expired"
        if now >= self.due:
            self.due = now + 1
            with self.server.lock:
                return (
                    "traffic",
                    f"{int(self.until - now)} {len(self.server.active)} {self.server.total}",
                )

    def close(self):
        s, self.server = self.server, None
        if s:
            s.finish()
