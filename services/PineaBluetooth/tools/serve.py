"""Local launcher. Serves one HTML response only. No pairing or scanning here."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import webbrowser
import time


class Page(BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path not in ('/', '/send.html'):
            self.send_error(404)
            return
        body = Path(__file__).with_name('send.html').read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.server.opened = True


if __name__ == '__main__':
    with HTTPServer(('127.0.0.1', 0), Page) as server:
        server.opened = False
        timeout = time.monotonic() + 90
        url = 'http://127.0.0.1:%d/send.html' % server.server_address[1]
        print(url, flush=True)
        webbrowser.open(url)
        while not server.opened and time.monotonic() < timeout:
            server.timeout = max(0.1, timeout - time.monotonic())
            server.handle_request()
