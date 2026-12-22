"""Only loopback POST and synthetic metrics. No real camera."""

from pathlib import Path
import unittest, sys, threading, json, http.server, time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import monitor_adapter as mod


def data():
    return dict(
        cpu=dict(usage=[55, 88, 66]),
        mem=dict(used=2048, total=4096, swap_used=0, swap_total=0),
        net={"test": dict(speed_rx=182, speed_tx=54), "other": dict(speed_rx=12, speed_tx=42)},
        temp=dict(cpu=[45.4]),
    )


class Monitor(unittest.TestCase):
    def test_samples(self):
        fields = mod.metrics(data()).split()
        self.assertEqual(fields[:7], "2048 4096 0 0 194 96 454".split())
        self.assertEqual(fields[8:], ["55", "88", "66"])
        self.assertEqual(len(fields[7]), 8)

    def test_missing_or_invalid(self):
        for val in (False, 101, -1, float("nan"), float("inf"), "5"):
            p = data()
            p["cpu"]["usage"] = [val]
            with self.assertRaises(ValueError):
                mod.metrics(p)
        p = data()
        p["mem"]["total"] = 0
        with self.assertRaises(ValueError):
            mod.metrics(p)

    def test_only_lan_pairing(self):
        self.assertEqual(mod.endpoint("http://192.168.7.12:9999/"), ("192.168.7.12", 9999))
        for bad in (
            "http://localhost:8000",
            "http://127.0.0.1:9999",
            "http://10.1.2.3:90",
            "http://10.1.2.3:8821/path",
            "http://user@10.2.3.4:9000",
            "http://8.8.8.8:1999",
            "https://10.2.3.4:7777",
        ):
            with self.assertRaises(ValueError):
                mod.endpoint(bad)

    def test_transport(self):
        class Site(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data()).encode())

        d = mod.MonitorAdapter()
        self.assertEqual(d.mode, "local")
        with http.server.HTTPServer(("127.0.0.1", 0), Site) as h:
            t = threading.Thread(target=h.serve_forever, args=(0.03,))
            t.start()
            try:
                d.target = h.server_address
                self.assertEqual(d.request("monitor", "connect"), ("mode", "peer"))
                self.assertIsNone(d.read())
                d.thread.join(3)
                self.assertEqual(d.read()[0], "metrics")
                d.request("monitor", "off")
                self.assertIsNone(d.read())
            finally:
                d.close()
                h.shutdown()
                t.join(1)

    def test_release_failure(self):
        d = mod.MonitorAdapter()
        with patch.dict(sys.modules, {"maix": None}):
            self.assertEqual(d.request("monitor", "scan"), ("fault", "camera"))
            self.assertIsNone(d.cam)
            d.close()


if __name__ == "__main__":
    unittest.main()
