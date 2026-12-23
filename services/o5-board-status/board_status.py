"""Read-only PineaCam status tool. Runs on the board with Python 3 only."""

import json
import shutil
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import TCPServer

ADDRESS = ("127.0.0.1", 18765)
ENDPOINT = "/board-status"


def read_status(proc=Path("/proc"), root="/"):
    memory = {}
    for line in (proc / "meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            memory[key] = int(rest.split()[0]) / 1024
    disk = shutil.disk_usage(root)
    uptime = int(float((proc / "uptime").read_text().split()[0]))
    days, seconds = divmod(uptime, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    duration = (f"{days}天" if days else "") + (f"{hours}小时" if hours else "")
    duration += f"{minutes}分钟" if uptime >= 60 else f"{seconds}秒"
    return {
        "memory_available_mib": round(memory["MemAvailable"], 1),
        "memory_total_mib": round(memory["MemTotal"], 1),
        "root_free_gib": round(disk.free / 2**30, 2),
        "root_total_gib": round(disk.total / 2**30, 2),
        "uptime_seconds": uptime,
        "summary": (
            f"系统可用内存约 {memory['MemAvailable']:.0f} MiB，共 {memory['MemTotal']:.0f} MiB。"
            f"根分区剩余 {disk.free / 2**30:.1f} GiB，共 {disk.total / 2**30:.1f} GiB。"
            f"已开机 {duration}。"
        ),
    }


class LocalStatusServer(HTTPServer):
    def server_bind(self):
        # HTTPServer normally does reverse DNS during bind. Only the literal
        # IPv4 loopback is needed, and the service cannot initiate connections.
        if self.server_address[0] != ADDRESS[0]:
            raise ValueError("Loopback only")
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class StatusHandler(BaseHTTPRequestHandler):
    timeout = 3

    def log_request(self, code="-", size="-"):
        # Do not record request targets, query strings, headers or bodies.
        print("board-status HTTP", int(code) if isinstance(code, int) else "-", file=sys.stderr)

    def log_message(self, format, *args):
        pass

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reject(self, code, message):
        # A client may still be writing the body when the header is rejected.
        # Send the error immediately, then discard at most one small read.
        # Closing a socket with unread data can reset the connection on Windows.
        self.close_connection = True
        self.reply(code, {"error": message})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 0 and not self.headers.get("Transfer-Encoding"):
                self.connection.settimeout(0.1)
                self.rfile.read1(min(size, 4096))
        except (OSError, ValueError):
            pass

    def do_POST(self):
        if self.path != ENDPOINT:
            return self.reject(404, "Unknown path")
        if self.headers.get("Transfer-Encoding"):
            return self.reply(400, {"error": "Use Content-Length"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 1024:
                return self.reject(413, "Invalid body size")
            if size and json.loads(self.rfile.read(size)) != {}:
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Expected {}"})
        try:
            result = read_status()
        except (OSError, KeyError, ValueError, IndexError):
            return self.reply(503, {"error": "当前无法读取板子状态，请稍后重试。"})
        self.reply(200, result)


if __name__ == "__main__":
    with LocalStatusServer(ADDRESS, StatusHandler) as server:
        server.serve_forever()
