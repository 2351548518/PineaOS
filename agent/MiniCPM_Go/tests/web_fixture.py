"""Ephemeral UI fixture: no board, login, real chats, or network calls."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json, time, threading

root = Path(__file__).resolve().parents[1] / "web"
sid = {"id": "1", "name": "日常", "active": "1"}
data = {
    "home": {"session": sid, "counts": {"pending": 0}, "available_mib": 301, "key": "no"},
    "sessions": {"sessions": [sid]},
    "tasks": {"jobs": []},
    "history": {"events": []},
    "files": {"files": []},
    "apps": {"apps": [{"id": "camera", "name": "相机"}]},
}


class UI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path not in ("/", "/ui.js", "/favicon.ico"):
            return self.send_error(404)
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8" if self.path == "/" else "application/javascript",
        )
        self.end_headers()
        if self.path != "/favicon.ico":
            self.wfile.write((root / ("index.html" if self.path == "/" else "ui.js")).read_bytes())

    def do_POST(self):
        name = self.path.split("/")[-1]
        arg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if name == "note":
            data["history"]["events"].insert(
                0, dict(kind="note", text=arg["text"], id=1, ts=int(time.time()))
            )
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data.get(name, {})).encode())


with HTTPServer(("127.0.0.1", 18768), UI) as s:
    timer = threading.Timer(300, s.shutdown)
    timer.daemon = True
    timer.start()
    s.serve_forever()
