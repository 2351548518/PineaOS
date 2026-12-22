"""Local-only PC control panel and interactive, opt-in companion. No model shell."""

import argparse
from contextlib import closing
import getpass
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import threading
import time
import webbrowser

sys.path.insert(0, str(Path(__file__).resolve().parent))
from board import ROOT, HOST, connect, paramiko


class Relay:
    def __init__(self, transport):
        self.t = transport
        with paramiko.SFTPClient.from_transport(self.t) as sftp:
            with sftp.open("/var/lib/minicpm-go/admin.token", "rb") as f:
                self.admin = f.read().decode("ascii").strip()
        self.local = secrets.token_hex(32)

    def request(self, path, body=None):
        with closing(
            self.t.open_channel('direct-tcpip', ("127.0.0.1", 18766), ("127.0.0.1", 0), timeout=6)
        ) as c:
            c.settimeout(10)
            method = "GET" if body is None else "POST"
            data = body or b""
            c.sendall(
                (
                    f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:18766\r\nX-Go-Token: {self.admin}\r\n"
                    f"Connection: close\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n"
                ).encode()
                + data
            )
            with HTTPResponse(c) as res:
                res.begin()
                return res.status, res.getheader("Content-Type"), res.read()

    def pc(self, **args):
        status, _, body = self.request("/v1/pc", json.dumps(args).encode())
        if status != 200:
            raise ValueError("PC task no longer pending")
        return json.loads(body)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ("/", "/ui.js"):
            return self.send_error(404)
        self.forward(None)

    def do_POST(self):
        valid = {
            "/v1/" + r
            for r in (
                "home",
                "sessions",
                "files",
                "history",
                "apps",
                "tasks",
                "note",
                "audio",
                "info",
            )
        }
        if self.path not in valid or not secrets.compare_digest(
            self.headers.get("X-Go-Token", ""), self.server.relay.local
        ):
            return self.send_error(403)
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or len(length) > 7 or int(length) > 3000000:
            return self.send_error(413)
        body = self.rfile.read(int(length))
        if self.path == "/v1/tasks":
            try:
                request = json.loads(body)
                if request.get("op") == "approve" and request.get("app"):
                    return self.send_error(403)
            except (ValueError, AttributeError):
                return self.send_error(400)
        self.forward(body)

    def forward(self, body):
        if self.headers.get("Host") != "127.0.0.1:" + str(self.server.server_port):
            return self.send_error(403)
        try:
            code, typ, data = self.server.relay.request(self.path, body)
        except (OSError, EOFError, paramiko.SSHException):
            return self.send_error(502)
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def command(action, root):
    if action == "status":
        return f"{platform.system()} {platform.release()} · 空闲 {shutil.disk_usage(root).free // 2**30} GiB"
    safe = [
        p
        for p in root.iterdir()
        if not p.is_symlink()
        and not p.name.startswith(".")
        and not any(
            k in p.name.lower() for k in ("key", "password", "credential", "secret", "token")
        )
    ]
    if action == "files":
        return "\n".join(sorted(p.name for p in safe)[:70]) or "空目录"
    if action == "git":
        r = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "--no-optional-locks",
                "status",
                "--short",
                "--",
                ".",
            ],
            shell=False,
            cwd=root,
            timeout=15,
            capture_output=True,
        )
        return (
            (r.stdout.decode("utf8", "replace")[:1500] or "工作区无改动")
            if r.returncode == 0
            else "无法读取 Git 状态"
        )
    if action == "build":
        files = [
            p for p in safe if p.suffix == ".py" and p.is_file() and p.stat().st_size <= 300000
        ]
        errors = []
        for p in files[:50]:
            try:
                compile(p.read_bytes(), p.name, "exec")
            except (SyntaxError, ValueError) as err:
                errors.append(f"{p.name}: {type(err).__name__}")
        return (
            "\n".join(errors)
            or f"根目录 {min(50, len(files))} 个 Python 文件语法检查通过，未运行代码"
        )
    raise ValueError("Unsupported action")


def serve(relay, root, port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.relay = relay
        threading.Thread(target=http.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{http.server_port}/"
        print("本地工作台", url, "· 关闭此窗口或按 Ctrl+C 结束")
        webbrowser.open(url + "#" + relay.local)
        try:
            while relay.t.is_active():
                if root:
                    for j in relay.pc(op="list")["jobs"]:
                        label = {
                            "files": "列出目录",
                            "status": "电脑状态",
                            "git": "Git 状态",
                            "build": "检查 Python 语法",
                        }.get(j["text"])
                        if not label:
                            continue
                        approved = (
                            input(
                                f"任务 #{j['id']} {label} · {root}，是否执行并将结果回传给板子？[y/N] "
                            ).lower()
                            == "y"
                        )
                        if not any(item["id"] == j["id"] for item in relay.pc(op="list")["jobs"]):
                            continue
                        if approved:
                            try:
                                output = command(j["text"], root)
                            except (ValueError, OSError, subprocess.TimeoutExpired):
                                output = "操作失败"
                            relay.pc(op="finish", id=j["id"], output=output)
                        else:
                            relay.pc(op="reject", id=j["id"])
                time.sleep(3)
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            http.shutdown()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=HOST)
    p.add_argument("--port", type=int, default=18767)
    p.add_argument(
        "--allow-pc", type=Path, help="Optional directory for interactive PC task approval"
    )
    args = p.parse_args()
    if args.allow_pc and not args.allow_pc.is_dir():
        p.error("Folder not found")
    with connect(args.host) as t:
        serve(Relay(t), args.allow_pc.resolve() if args.allow_pc else None, args.port)
