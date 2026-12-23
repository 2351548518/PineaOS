import json
import io
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import board_status as status
import configure

TOOL = json.loads((configure.HERE / "tool.json").read_text("utf8"))


class StatusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_memory_storage_and_time(self):
        (self.root / "meminfo").write_text(
            "MemTotal: 458752 kB\nMemFree: 4096 kB\nMemAvailable: 307200 kB\n"
        )
        (self.root / "uptime").write_text("93784.99 100000")
        with patch("board_status.shutil.disk_usage") as usage:
            usage.return_value.total = 58 * 2**30
            usage.return_value.free = 49 * 2**30
            data = status.read_status(self.root)
        self.assertEqual(data["memory_available_mib"], 300)
        self.assertEqual(data["memory_total_mib"], 448)
        self.assertEqual(data["root_free_gib"], 49)
        self.assertEqual(data["root_total_gib"], 58)
        self.assertEqual(data["uptime_seconds"], 93784)
        self.assertIn("1天2小时3分钟", data["summary"])

    def test_full_template_and_existing_config(self):
        config = self.root / "o5_config.json"
        template = self.root / "config.example.json"
        original = {
            "foreground": {"protocolVersion": "5", "omniMode": "video", "voice": "custom"},
            "tools": {"custom": {"http": [{"name": "other"}], "mcp": [{"name": "keep"}]}},
            "audio": {"outputVolume": 42},
        }
        template.write_text(json.dumps(original))
        configure.install(config, template, TOOL)
        configure.install(config, template, TOOL)
        self.assertEqual(list(self.root.glob("*.bak")), [])
        expected = json.loads(template.read_bytes())
        expected["tools"]["custom"]["http"].append(TOOL)
        self.assertEqual(json.loads(config.read_bytes()), expected)
        config.write_bytes(template.read_bytes())
        configure.install(config, template, TOOL)
        self.assertEqual(json.loads(config.read_bytes()), expected)
        self.assertEqual(next(self.root.glob("*.bak")).read_bytes(), template.read_bytes())
        with self.assertRaises(ValueError):
            configure.register(expected, dict(TOOL, url="different"))

    def test_post_contract(self):
        url = urlsplit(TOOL["url"])
        self.assertEqual((url.hostname, url.port), status.ADDRESS)
        server = status.LocalStatusServer((url.hostname, 0), status.StatusHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def post(path, body):
            conn = HTTPConnection(*server.server_address, timeout=3)
            try:
                conn.request("POST", path, body, {"Content-Type": "application/json"})
                res = conn.getresponse()
                return res.status, json.loads(res.read())
            finally:
                conn.close()

        with patch("board_status.read_status", return_value={"summary": "可用内存"}) as read:
            self.assertEqual(post(url.path, "{}"), (200, {"summary": "可用内存"}))
            self.assertEqual(post(url.path, '{"path":"/"}')[0], 400)
            self.assertEqual(post(url.path, "bad")[0], 400)
            self.assertEqual(post(url.path, "x" * 1025)[0], 413)
            self.assertEqual(post("/other", "{}")[0], 404)
            read.assert_called_once()
            read.side_effect = OSError
            self.assertEqual(post(url.path, "{}")[0], 503)

    def test_rejection_sends_error_first_and_bounds_discard(self):
        for size in (1025, 10**10):
            http = Mock()
            http.headers = {"Content-Length": str(size)}
            http.rfile.read1.side_effect = TimeoutError
            status.StatusHandler.reject(http, 413, "Invalid body size")
            self.assertTrue(http.close_connection)
            self.assertEqual(http.mock_calls[0][0], "reply")
            http.connection.settimeout.assert_called_once_with(0.1)
            http.rfile.read1.assert_called_once_with(min(size, 4096))
            http.rfile.read.assert_not_called()

    def test_no_dns_or_external_binding(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected DNS lookup")):
            with status.LocalStatusServer(("127.0.0.1", 0), status.StatusHandler) as server:
                self.assertEqual((server.server_name, server.server_port), server.server_address)
            with self.assertRaisesRegex(ValueError, "Loopback only"):
                status.LocalStatusServer(("0.0.0.0", 0), status.StatusHandler)

    def test_journal_receives_no_request_data(self):
        handler = status.StatusHandler.__new__(status.StatusHandler)
        handler.requestline = "POST /board-status?private-data HTTP/1.1"
        with patch("sys.stderr", new_callable=io.StringIO) as log:
            handler.log_request(200)
            handler.log_error("Invalid request %s", handler.requestline)
            self.assertEqual(log.getvalue(), "board-status HTTP 200\n")


if __name__ == "__main__":
    unittest.main()
