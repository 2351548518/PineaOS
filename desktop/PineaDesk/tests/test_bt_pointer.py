"""No real device accesses. Feed synthetic Linux reports through the host gate."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "native")]
import bt_pointer as bt
import main


def report(dx=0, dy=0, pressed=None):
    events = [(2, 0, dx), (2, 1, dy)]
    if pressed is not None:
        events.append((1, bt.BTN_LEFT, pressed))
    return b"".join(bt.REPORT.pack(0, 0, *e) for e in events + [(0, 0, 0)])


class Device(unittest.TestCase):
    def test_only_verified_mouse_is_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            sysdir = Path(folder)
            for i, (bus, rel, low) in enumerate(
                [
                    ("0003", "3", 0),
                    ("0005", "1", 0),
                    ("0005", "3", 0x40000000),
                    ("0005", "3", 0),
                    ("0005", "3", 0),
                ]
            ):
                node = sysdir / f"event{i}"
                d = node / "device"
                (d / "id").mkdir(parents=True)
                (d / "capabilities").mkdir()
                (d / "id/bustype").write_text(bus)
                (d / "capabilities/rel").write_text(rel)
                (d / "capabilities/key").write_text(f"10000 0 0 0 {low:x}")
                (node / "dev").write_text("13:64")
            with (
                patch.object(bt.os, "open", side_effect=[33, 34]) as op,
                patch.object(bt.os, "close") as close,
                patch.object(bt.os, "O_NOFOLLOW", 0, create=True),
                patch.object(bt.os, "O_NONBLOCK", 0, create=True),
                patch.object(bt.os, "O_CLOEXEC", 0, create=True),
                patch.object(bt.os, "makedev", return_value=3, create=True),
                patch.object(bt, "_verify", side_effect=[False, True]),
            ):
                self.assertEqual(bt._open_mouse(sysdir, sysdir), 34)
                self.assertEqual(
                    [call.args[0].name for call in op.call_args_list], ["event3", "event4"]
                )
                close.assert_called_once_with(33)

    def test_bitsets_and_bus(self):
        self.assertEqual(bt._bitmap("10000 0 0 0 0", 64), 1 << bt.BTN_LEFT)
        self.assertEqual(bt._bitmap("10000 0 0 0 0 0 0 0 0", 32), 1 << bt.BTN_LEFT)
        self.assertFalse(bt._mouse(5, 3, 0))
        self.assertFalse(bt._mouse(5, 3, (1 << bt.BTN_LEFT) | (1 << 30)))
        self.assertFalse(bt._mouse(3, 3, 1 << bt.BTN_LEFT))
        self.assertTrue(bt._mouse(5, 3, 1 << bt.BTN_LEFT))


class Input(unittest.TestCase):
    def setUp(self):
        self.host = main.Host.__new__(main.Host)
        self.host.touch_wait_fd = 4
        self.host.refresh_pointer = Mock()
        self.touch = NS(
            read=Mock(return_value=(2, 3, 0)), available=Mock(return_value=False), close=Mock()
        )
        self.pointer = bt.Pointer(self.host, self.touch)
        self.pointer.fd = 9
        self.host.touch = self.host.pointer = self.pointer
        read = patch.object(bt.os, "read", side_effect=BlockingIOError)
        self.read = read.start()
        self.addCleanup(read.stop)

    def test_fast_press_drag_release_use_existing_gate(self):
        gate = main.Gate(self.pointer)
        gate.enabled = True
        self.assertEqual(gate.read(), (0, 0, 0))
        self.read.side_effect = [
            report(-80, -200, 1) + report(40, 5) + report(22, 12) + report(0, 0, 0),
            BlockingIOError(),
        ]
        self.assertEqual(gate.read(), (240, 40, 1))
        self.assertTrue(gate.available())
        self.assertEqual(gate.read(), (302, 57, 1))
        self.assertEqual(gate.read(), (302, 57, 0))
        self.assertEqual(self.pointer.read0(), (302, 57, 0))
        self.host.refresh_pointer.assert_called()

    def test_touch_preempts_held_mouse_and_release_cannot_replay(self):
        self.pointer._packet(report(4, -4, 1))
        self.assertEqual(self.pointer.read(), (324, 236, 1))
        self.touch.read.return_value = (70, 90, 1)
        self.assertEqual(self.pointer.read(), (324, 236, 0))
        self.assertFalse(self.pointer.visible)
        self.assertEqual(self.pointer.read(), (70, 90, 1))
        self.touch.read.return_value = (70, 90, 0)
        self.assertEqual(self.pointer.read(), (70, 90, 0))
        self.pointer._packet(report(-88, 22) + report(0, 0, 0))
        self.assertEqual(self.pointer.read(), (70, 90, 0))
        self.assertEqual(self.pointer.read(), (70, 90, 0))
        self.assertFalse(self.pointer.visible)
        self.pointer._packet(report(3, 1, 1))
        self.assertEqual(self.pointer.read(), (327, 237, 1))

    def test_disconnect_releases_click_and_disables_wait(self):
        self.pointer._packet(report(-9999, 9999, 1))
        self.assertEqual(self.pointer.read(), (0, 479, 1))
        self.read.side_effect = OSError
        with patch.object(bt.os, "close") as close:
            self.assertEqual(self.pointer.read(), (0, 479, 0))
            close.assert_called_once_with(9)
        self.assertIsNone(self.pointer.fd)
        self.assertFalse(self.pointer.visible)
        self.assertEqual(self.pointer.read(), (2, 3, 0))
        self.assertFalse(self.pointer.available(70))
        self.touch.available.assert_called_once_with(70)

    def test_no_mouse_no_extra_paints_or_timer(self):
        self.pointer.fd = None
        self.host.core = Mock()
        with patch.object(bt, "_open_mouse", return_value=None) as probe:
            for _ in range(50):
                self.assertEqual(self.pointer.read(), (2, 3, 0))
                self.host.wait_desktop(85)
            probe.assert_called_once()
        self.host.refresh_pointer.assert_not_called()
        self.assertEqual(self.host.core.wait.call_count, 50)
        self.host.core.wait.assert_called_with(self.host, 85)

    def test_wait_preserves_sensor_and_desktop_input(self):
        h = self.host
        h.pressed = h.drag = None
        h.buddy = NS(sensor=NS(sock=18))
        with patch.object(bt.select, "select", return_value=([9], [], [])) as poll:
            h.wait_desktop(85)
            poll.assert_called_once_with([9, 4, 18], [], [], 0.085)
            h.pressed = (1, 10, 0)
            h.wait_desktop(9)
            self.assertEqual(poll.call_args.args[0], [9, 4])
            self.assertTrue(self.pointer.available(9))

    def test_ignored_non_pointer_keys_and_wheel(self):
        self.pointer._packet(
            b"".join(
                bt.REPORT.pack(0, 0, *e) for e in [(2, 8, 1), (1, 30, 1), (1, 273, 1), (0, 0, 0)]
            )
        )
        self.assertEqual(self.pointer.read(), (2, 3, 0))
        self.host.refresh_pointer.assert_not_called()


class Display(unittest.TestCase):
    def setUp(self):
        h = self.host = main.Host.__new__(main.Host)
        h.ending = False
        h.image = NS(
            Format=NS(FMT_RGB888=3, FMT_RGBA8888=4),
            from_bytes=lambda w, height, fmt, raw, copy: raw,
        )
        h.present_fixed = Mock()
        h.pointer = bt.Pointer(h, None)
        h.pointer.visible = True

    def test_rgb_rgba_clipped_and_pristine_through_move_and_hide(self):
        h = self.host
        for channels in (3, 4):
            op = b"R" if channels == 3 else b"Q"
            raw = bytes(640 * 480 * channels)
            h.pointer.x, h.pointer.y, h.pointer.visible = 639, 479, True
            h.scanout(op, raw, raw, op)
            self.assertIs(h.buffer, raw)
            self.assertIsNone(h.visible_buffer)
            last = h.present_fixed.call_args.args[0]
            self.assertEqual(len(last), len(raw))
            self.assertEqual(last[:-channels], raw[:-channels])
            self.assertNotEqual(last[-channels:], raw[-channels:])
            h.pointer.x, h.pointer.y = 10, 5
            h.refresh_pointer()
            self.assertEqual(h.present_fixed.call_args.args[0][-channels:], raw[-channels:])
            h.pointer.visible = False
            h.refresh_pointer()
            self.assertIs(h.present_fixed.call_args.args[0], raw)
            self.assertIsNone(h.pointer_frame)

    def test_panel_cursor_preserves_hidden_app_and_hardware_coordinates(self):
        h = self.host
        h.buffer = bytes([37]) * (640 * 480 * 4)
        panel = bytes(640 * 480 * 3)
        h.controls = NS(visible=True, pixels=panel)
        h.show_panel(panel)
        h.refresh_pointer()
        self.assertIs(h.panel_frame, panel)
        self.assertEqual(len(h.present_fixed.call_args.args[0]), len(panel))
        self.assertEqual(h.present_fixed.call_args.args[0][0], 0)
        h.graphics = bt.PointerPlane(NS(rows=480, show=Mock(return_value=True)), h.pointer)
        h.present_fixed.reset_mock()
        h.refresh_pointer()
        h.present_fixed.assert_not_called()
        full = h.graphics.layer.show.call_args.args[0]
        self.assertNotEqual(full, panel)
        self.assertIs(h.pointer.paint(panel, 200), panel)
        partial = h.pointer.paint(panel, 300)
        first = ((240 + 480 - 300) * 640 + 320) * 3
        self.assertEqual(partial[:first], panel[:first])
        self.assertNotEqual(partial[first], 0)


if __name__ == "__main__":
    unittest.main()
