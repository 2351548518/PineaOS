"""Offline inventory checks. No installed apps or board access are needed."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import audit_apps as audit


class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.apps = Path(tmp.name).resolve() / "apps"
        self.apps.mkdir()
        self.desk = ROOT / "app"
        self.info = self.apps / "app.info"
        self.info.write_text("\ufeff[basic]\nversion=1\n", encoding="utf-8")

    def install(self, key, source="", entry="main.py"):
        folder = self.apps / key
        folder.mkdir()
        with self.info.open("a", encoding="utf-8") as out:
            out.write(f"[{key}]\nname[zh]=测试\nexec={entry}\n")
        path = folder / entry
        path.write_text(source, encoding="utf-8")
        return path

    def rows(self):
        return audit.audit(self.apps, self.desk)

    def test_registry_and_compiled_entries(self):
        self.install("launcher")
        self.install("pinea_desk")
        self.install("shell_app", entry="main.sh")
        self.install("settings", entry="settings")
        self.install("empty").unlink()
        (self.apps / "shell_app" / "main.py").write_text("bad syntax!", encoding="utf-8")
        with self.info.open("a", encoding="utf-8") as out:
            out.write("[../outside]\n[bad;id]\n[settings]\nexec=main.py\n")
        rows = self.rows()
        self.assertEqual(
            [(r["id"], r["entry"]) for r in rows],
            [("shell_app", "shell"), ("settings", "native"), ("empty", "invalid")],
        )
        self.assertTrue(all(not r["sha256"] and r["fit"] == "exclusive" for r in rows))

    def test_method_and_alias_resolution(self):
        self.install(
            "demo",
            """
from maix import display as lcd, camera, audio, nn
from maix.touchscreen import TouchScreen as TS
W = 640
class Demo:
    def __init__(self):
        self.screen = lcd.Display(W, height=480)
        self.input = TS()
    def frame(self):
        screen = self.screen
        screen.show(camera.Camera().read())
        self.input.available()
        self.input.read()
        audio.Recorder()
        audio.Player()
        nn.YOLO11()
""",
        )
        (row,) = self.rows()
        self.assertEqual(
            row["uses"], ["audio", "camera", "display", "mic", "model", "show", "touch"]
        )
        self.assertEqual(row["unsupported"], [])
        self.assertEqual(row["route"], "exclusive")

    def test_adapter_mismatch(self):
        self.install(
            "unsupported",
            """
import maix as mx
Display = mx.display.Display
d = Display(800, H, device='/dev/fb0')
d.show(img)
d.add_channel()
mx.touchscreen.TouchScreen().read0()
""",
        )
        (row,) = self.rows()
        self.assertEqual(
            row["unsupported"],
            ["display.add_channel", "display.device", "display.width", "touch.read0"],
        )
        self.assertTrue({"dynamic-height", "raw-io"}.issubset(row["risks"]))
        self.assertEqual(row["fit"], "unsupported")

    def test_system_and_dynamic_features(self):
        self.install(
            "utility",
            """
import subprocess as sp
from maix import app, sys, key
from maix.peripheral import uart
from http.client import HTTPConnection
app.switch_app("settings")
key.Key()
uart.UART()
sp.Popen(["ignored"])
sys.reboot()
getattr(module, attr)()
HTTPConnection("localhost")
""",
        )
        (row,) = self.rows()
        self.assertEqual(row["uses"], ["handoff", "network", "peripheral"])
        self.assertTrue(
            {"lifecycle", "listener", "system", "process", "dynamic", "no-show"}.issubset(
                row["risks"]
            )
        )
        self.assertEqual(row["fit"], "review")

    def test_corrupt_or_large_source_does_not_abort_inventory(self):
        self.install("broken", "this is invalid syntax!")
        self.install("large", " " * (audit.LIMIT + 1))
        current = self.install("benchmark", "pass")
        bad, large, row = self.rows()
        self.assertEqual(bad["risks"], ["unreadable"])
        self.assertEqual(large["risks"], ["unreadable"])
        self.assertEqual(row["sha256"], hashlib.sha256(current.read_bytes()).hexdigest())
        self.assertEqual(row["route"], "unverified")

    def test_helpers_are_flagged_but_never_read(self):
        path = self.install("helper_demo", "from worker import test\n")
        (path.parent / "worker.py").write_text(
            "from maix.audio import Recorder\nRecorder()\n", encoding="utf-8"
        )
        (row,) = self.rows()
        self.assertIn("helpers", row["risks"])
        self.assertNotIn("mic", row["uses"])

    def test_no_imports_execution_or_literal_output(self):
        marker = self.apps / "marker"
        source = (
            "from pathlib import Path\n"
            f"Path({str(marker)!r}).touch()\n"
            "import missing_dependency\n"
            "print('literal-should-stay-private')\n"
            "print('literal-should-stay-private' is 123)\n"
        )
        before = self.install("example", source)
        self.install("broken", "invalid 'literal-should-stay-private' syntax")
        original = before.read_bytes()
        args = ["--root", str(self.apps), "--desk", str(self.desk)]
        for option in ([], ["--json"]):
            stream = StringIO()
            err = StringIO()
            with redirect_stdout(stream), redirect_stderr(err):
                audit.main(args + option)
            text = stream.getvalue()
            self.assertNotIn("literal-should-stay-private", text)
            self.assertEqual(err.getvalue(), "")
            self.assertFalse(marker.exists())
            self.assertEqual(before.read_bytes(), original)
            if option:
                self.assertEqual(json.loads(text), self.rows())
            else:
                self.assertEqual(len(text.splitlines()), 3)
                self.assertTrue(all(len(line.split("\t")) == 8 for line in text.splitlines()))


if __name__ == "__main__":
    unittest.main()
