import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from native_input import Contacts, Stream, EVENT, packet


class InputTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.contacts = Contacts(lambda *args: self.events.append(args))
        self.sample = self.contacts.sample
        self.sample(0, 0, 0)

    def test_navigate_without_press(self):
        for x, y, u, v, nav in [
            (0, 236, 101, 236, "back"),
            (636, 200, 431, 221, "back"),
            (220, 475, 225, 330, "home"),
            (220, 11, 251, 270, "settings"),
        ]:
            c = Contacts(self.fail)
            c.sample(0, 0, 0)
            c.sample(x, y, 1)
            c.sample(u, v, 1)
            c.sample(u, v, 0)
            self.assertEqual(c.action, nav)

    def test_interior_drag_out(self):
        self.sample(280, 185, 1)
        self.sample(280, 185, 1)
        self.sample(639, 479, 1)
        self.sample(0, 0, 0)
        self.sample(0, 0, 0)
        self.assertEqual(self.events, [(280, 185, 1), (639, 479, 1), (639, 479, 0)])
        self.assertIsNone(self.contacts.action)

    def test_cancel_and_tap(self):
        self.sample(3, 182, 1)
        self.sample(50, 240, 1)
        self.sample(0, 0, 0)
        self.sample(3, 182, 1)
        self.assertFalse(self.events)
        self.sample(0, 0, 0)
        self.assertEqual(self.events, [(3, 182, 1), (3, 182, 0)])

    def test_loading_waits_for_actual_lift(self):
        touch = Mock()
        touch.read.return_value = (5, 104, 1)
        touch.read0.side_effect = [(200, 104, 1), (0, 0, 0)]
        stream = Stream(touch)
        stream.checked = True
        stream.contacts.emit = self.fail
        self.assertIsNone(stream.tick(1.0, False))
        self.assertIsNone(stream.tick(1.1, True))
        self.assertIsNone(stream.tick(1.2, True))
        self.assertFalse(stream.contacts.blocked)
        with self.assertRaises(RuntimeError):
            stream.write(0, 0, 1)

    def test_packet(self):
        for y in [0, 367, 368, 456, 479]:
            result = [
                (typ, code, val) for _, _, typ, code, val in EVENT.iter_unpack(packet(639, y, 1))
            ]
            self.assertEqual(result, [(3, 53, 367 - y), (3, 54, 639), (1, 330, 1), (0, 0, 0)])
        for bad in [(-1, 3, 0), (640, 9, 0), (0, 480, 1), (0, 0, 2)]:
            with self.assertRaises(ValueError):
                packet(*bad)


if __name__ == "__main__":
    unittest.main()
