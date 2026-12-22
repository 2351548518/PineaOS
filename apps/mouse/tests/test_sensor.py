"""Host tests. Fake hardware only. No sensor access or persistent user files."""

import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "app"), str(BASE.parents[1] / "frameworks/PineaSDK/app")]
import sensor_adapter as app


class TestMouse(unittest.TestCase):
    def setUp(self):
        self.mouse = Mock()
        self.mouse.write.return_value = 0
        dev = Obj(hid=Obj(DeviceType=Obj(DEVICE_MOUSE=1), Hid=Mock(return_value=self.mouse)))
        p = patch.dict(sys.modules, {"maix": dev})
        p.start()
        self.addCleanup(p.stop)
        self.a = app.SensorAdapter()
        self.addCleanup(self.a.close)
        self.send = lambda cmd: self.a.request("pointer", cmd)
        self.assertEqual(self.send("left"), ("pointer", "off"))
        dev.hid.Hid.assert_not_called()
        self.assertEqual(self.send("on"), ("pointer", "on"))
        self.mouse.write.assert_not_called()

    def test_drag(self):
        self.send("hold")
        self.send("move 20 -30")
        self.mouse.write.assert_called_with([1, 20, -30, 0])
        self.send("release")
        self.mouse.write.assert_called_with([0, 0, 0, 0])
        self.send("wheel -1")
        self.mouse.write.assert_called_with([0, 0, 0, -1])
        self.assertEqual(self.send("move 128 0"), ("pointer", "error"))
        self.mouse.close.assert_called_once()

    def test_timeout(self):
        self.send("hold")
        self.a.deadline = 0.0
        self.assertEqual(self.a.read(), ("pointer", "timeout"))
        self.mouse.write.assert_called_with([0, 0, 0, 0])
        self.mouse.close.assert_called_once()
        self.assertEqual(self.send("right"), ("pointer", "off"))


if __name__ == "__main__":
    unittest.main()
