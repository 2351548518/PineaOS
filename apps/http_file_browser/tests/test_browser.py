"""One-time local fixtures only. All servers bind 127.0.0.1 and a random port."""

import sys, tempfile, hashlib, http.client, socket, unittest, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import browser_adapter as b


class Share(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        (self.root / "d").mkdir()
        (self.root / "d" / "test.txt").write_bytes(b"hello world")
        (self.root / ".hidden").write_bytes(b"private")
        (self.root / "other.html").write_bytes(b"<b>plain</b>")
        self.server, self.pin = b.serve("127.0.0.1", 0, self.root)
        self.driver = b.BrowserAdapter()
        self.driver.server = self.server
        self.addCleanup(self.driver.close)
        self.jar = {}

    def ask(self, path="/", method="GET", payload=None, **headers):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        try:
            client.request(method, path, payload, dict(self.jar, **headers))
            r = client.getresponse()
            return r.status, r.read(), dict(r.getheaders())
        finally:
            client.close()

    def login(self):
        code, _, h = self.ask("/login", "POST", "pin=" + self.pin)
        self.assertEqual(code, 303)
        self.jar = {"Cookie": h["Set-Cookie"].split(";")[0]}

    def test_no_access_before_code(self):
        self.assertEqual(self.ask("/d/test.txt?view")[0], 401)
        self.assertEqual(self.ask("/login", "POST", b"pin=--------")[0], 403)
        self.assertEqual(self.ask(Host="example.test")[0], 400)
        self.login()
        self.assertIn(b"/d", self.ask()[1])
        self.assertNotIn(b".hidden", self.ask()[1])
        self.assertEqual(self.ask("/d/test.txt?view")[1], b"hello world")
        self.assertIn("attachment", self.ask("/other.html?view")[2]["Content-Disposition"])
        self.assertIn(
            hashlib.sha256(b"hello world").hexdigest().encode(), self.ask("/d/test.txt?hash")[1]
        )

    def test_partial_and_head(self):
        self.login()
        for spec, body in [("1-3", b"ell"), ("-5", b"world"), ("6-", b"world")]:
            result = self.ask("/d/test.txt", Range="bytes=" + spec)
            self.assertEqual(result[:2], (206, body))
            self.assertIn("Content-Range", result[2])
        for spec in ("99-", "-0", "1-3,7-8", "-", "9-3"):
            self.assertEqual(self.ask("/d/test.txt", Range="bytes=" + spec)[0], 416)
        self.assertEqual(self.ask("/d/test.txt", "HEAD")[1], b"")

    def test_root_only(self):
        self.login()
        for invalid in (
            "/%2Ehidden",
            "/d/../other.html",
            "/d%2ftest.txt",
            "/%2e%2e",
            "/d%5ctest.txt",
        ):
            self.assertEqual(self.ask(invalid)[0], 404)
        if os.name == "posix":
            (self.root / "elsewhere").symlink_to(self.root / "d")
            self.assertEqual(self.ask("/elsewhere/test.txt")[0], 404)
            os.link(self.root / "d/test.txt", self.root / "link")
            self.assertEqual(self.ask("/link")[0], 404)

    def test_stops_listening(self):
        self.driver.until = 0
        self.assertEqual(self.driver.read(), ("sharing", "expired"))
        self.assertIsNone(self.driver.server)
        self.assertFalse(self.server.worker.is_alive())
        with socket.socket() as probe:
            probe.settimeout(0.2)
            self.assertNotEqual(probe.connect_ex(self.server.server_address), 0)

    def test_no_auto_start(self):
        d = b.BrowserAdapter()
        self.assertIsNone(d.server)
        self.assertEqual(d.request("share", "0 8 9000"), ("sharing", "error"))
        self.assertIsNone(d.server)


if __name__ == "__main__":
    unittest.main()
