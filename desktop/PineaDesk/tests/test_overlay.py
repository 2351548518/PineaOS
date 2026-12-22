"""Synthetic frames and simulated physical contacts. Never start a service or a request."""

from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import lens
import main
import overlay

RAW = bytes((23, 85, 121)) * (640 * 480)
RGBA = bytes((31, 82, 193, 91)) * (640 * 480)
UP = (0, 0, 0)


class PetOverlay(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.pet = overlay.Overlay(
            {"skin": 0}, self.dir / "overlay-position.json", clock=lambda: self.now
        )
        self.pet.enter(overlay.DESKTOP)
        pref = patch.object(lens, "PREF", self.dir / "not-set.json")
        pref.start()
        self.addCleanup(pref.stop)
        network = patch.object(lens.Lens, "request", side_effect=AssertionError("no network"))
        self.request = network.start()
        self.addCleanup(network.stop)

    def touch(self, x, y, p, op=b"R", data=RAW):
        return self.pet.touch(x, y, p, op, data)

    def hold(self, op=b"R", data=RAW):
        self.assertEqual(self.touch(self.pet.x, self.pet.y, 1, op, data), UP)
        self.now += 0.76
        self.assertEqual(self.touch(self.pet.x, self.pet.y, 1, op, data), UP)
        self.assertFalse(self.pet.active)
        self.assertEqual(self.touch(0, 0, 0, op, data), UP)
        self.assertTrue(self.pet.active)

    def host(self):
        host = main.Host.__new__(main.Host)
        host.overlay = self.pet
        host.image, host.screen = Mock(), Mock()
        host.image.from_bytes.side_effect = lambda w, h, fmt, data, copy: data
        host.output(b"R", RAW)
        return host

    def test_default_off_and_chat_setting_is_separate(self):
        self.assertIsNone(overlay.load(self.dir))
        path = self.dir / "pet.json"
        for value in (
            "{}",
            "null",
            "{",
            '{"overlay": 1}',
            '{"overlay":"yes"}',
            '{"overlay":false}',
            '{"overlay":true}' + " " * 4100,
        ):
            path.write_text(value, encoding="utf8")
            self.assertIsNone(overlay.load(self.dir))
        path.write_text('{"visible":false,"overlay":true,"size":7,"skin":-1}', encoding="utf8")
        pet = overlay.load(self.dir)
        self.assertEqual((pet.skin, pet.size), (0, 42))
        host = self.host()
        host.overlay = None
        host.output(b"Q", RGBA)
        self.assertIs(host.screen.show.call_args.args[0], RGBA)
        self.assertIsNone(host.visible_buffer)

    def test_surface_scope_and_temporary_hide(self):
        for app in (None, "@stock", "settings", "minicpm_go"):
            self.pet.enter(app)
            self.assertIs(self.pet.present(b"R", RAW)[1], RAW)
            self.assertEqual(self.touch(self.pet.x, self.pet.y, 1), (self.pet.x, self.pet.y, 1))
            self.touch(*UP)
            self.assertFalse(self.pet.poll())
        self.pet.enter("benchmark")
        self.pet.until = 500
        with patch.object(overlay.time, "time", return_value=400):
            self.assertIs(self.pet.present(b"R", RAW)[1], RAW)
        with patch.object(overlay.time, "time", return_value=501):
            self.assertTrue(self.pet.poll())
            self.assertNotEqual(self.pet.present(b"R", RAW)[1], RAW)

    def test_sprites_are_local_and_inputs_are_clean(self):
        for skin in range(6):
            for size in range(3):
                pet = overlay.Overlay({"skin": skin, "size": size, "xp": 200})
                pet.enter("benchmark")
                for op, mode, data in ((b"R", "RGB", RAW), (b"Q", "RGBA", RGBA)):
                    shown, output = pet.present(op, data)
                    self.assertEqual((shown, len(output)), (op, len(data)))
                    self.assertIsInstance(output, bytes)
                    before = Image.frombytes(mode, (640, 480), data)
                    after = Image.frombytes(mode, (640, 480), output)
                    l, t, r, b = ImageChops.difference(before, after).getbbox()
                    self.assertTrue(l >= pet.x - pet.size // 2 and r <= 640)
                    self.assertTrue(t > 95 and b < 404)
                    self.assertEqual(before.tobytes(), data)
                    self.assertFalse(any(v is data for v in vars(pet).values()))

    def test_drag_persists_only_edge_and_height(self):
        x, y = self.pet.x, self.pet.y
        for event in ((x, y, 1), (323, 220, 1), (11, 475, 1)):
            self.assertEqual(self.touch(*event), UP)
        self.now += 1
        self.assertEqual(self.touch(*UP), UP)
        self.assertFalse(self.pet.active)
        self.assertEqual((self.pet.x, self.pet.y), (23, 369))
        saved = self.dir / "overlay-position.json"
        self.assertEqual(json.loads(saved.read_text()), {"side": "left", "y": 369})
        other = overlay.Overlay({}, saved)
        self.assertEqual((other.x, other.y), (23, 369))
        self.assertEqual(list(self.dir.iterdir()), [saved])

    def test_normal_swipe_cannot_be_stolen_and_tap_reacts(self):
        for event in ((92, 156, 1), (self.pet.x, self.pet.y, 1), (630, 320, 0)):
            self.assertEqual(self.touch(*event), event)
        self.assertEqual(self.touch(self.pet.x, self.pet.y, 1), UP)
        self.now += 0.1
        self.assertEqual(self.touch(*UP), UP)
        self.assertEqual(self.pet.reaction, "joy")
        self.assertIsNone(self.pet.lens)

    def test_dock_avoids_last_column_status_marks(self):
        self.assertEqual((self.pet.x, self.pet.y), (617, 251))
        for y in (143, 280):
            self.touch(self.pet.x, self.pet.y, 1)
            self.touch(self.pet.x, y, 1)
            self.touch(*UP)
            self.assertGreaterEqual(abs(self.pet.y - y), self.pet.size // 2 + 8)
        self.pet.enter("benchmark")
        self.touch(self.pet.x, self.pet.y, 1)
        self.touch(self.pet.x, 143, 1)
        self.touch(*UP)
        self.assertEqual(self.pet.y, 143)
        self.pet.enter(overlay.DESKTOP)
        self.assertGreaterEqual(self.pet.y, 172)

    def test_idle_client_can_open_lens_without_polling(self):
        host = self.host()
        self.pet.enter("benchmark")
        touch = Mock()
        touch.read.side_effect = [(self.pet.x, self.pet.y, 1), UP]
        gate = main.Gate(touch)
        gate.enabled, gate.blocked, gate.intercept = True, False, host.overlay_touch
        with patch.object(main.time, "monotonic", side_effect=lambda: self.now):
            gate.pump()
            self.now += 0.71
            gate.pump()
            host.overlay_tick()
        self.assertTrue(self.pet.active)
        self.assertIs(self.pet.lens.first[1], RAW)
        self.assertIsNone(gate.pending)
        self.pet.enter("minicpm_go")
        self.assertFalse(self.pet.active)
        self.assertIsNone(self.pet.lens.first)
        self.request.assert_not_called()

    def test_real_preview_only_uses_current_clean_rgba_and_close_restores(self):
        host = self.host()
        self.pet.enter("benchmark")
        host.output(b"Q", RGBA)
        self.assertIs(host.buffer, RGBA)
        self.assertIsNot(host.visible_buffer, RGBA)
        self.hold(b"Q", RGBA)
        assistant = self.pet.lens
        self.assertEqual(assistant.mode, "preview")
        self.assertIs(assistant.first[1], RGBA)
        self.assertIsNone(assistant.down)
        host.overlay_tick()
        self.assertEqual(len(host.visible_buffer), len(RAW))
        self.assertEqual(host.format, b"Q")
        self.assertIs(host.buffer, RGBA)
        # A changed raw frame behind the preview must reach Lens.present.
        host.output(b"R", RAW)
        self.assertIs(assistant.last[1], RAW)
        self.assertIs(assistant.first[1], RGBA)
        self.assertEqual(host.overlay_touch(545, 30, 1), UP)
        self.assertEqual(host.overlay_touch(*UP), UP)
        self.assertFalse(self.pet.active)
        host.overlay_tick()
        self.assertEqual(host.visible_buffer, self.pet.present(b"R", RAW)[1])
        self.assertIsNone(assistant.first)
        self.request.assert_not_called()

    def test_real_lens_gate_preview_pick_confirm_and_dispatch(self):
        host = self.host()
        self.pet.enter("benchmark")
        touch = Mock()
        touch.read.side_effect = [
            (self.pet.x, self.pet.y, 1),
            UP,
            (230, 228, 1),
            UP,
            (543, 319, 1),
            UP,
            UP,
        ]
        gate = main.Gate(touch)
        gate.enabled, gate.blocked, gate.intercept = True, False, host.overlay_touch
        self.assertEqual(gate.read(), UP)
        self.now += 0.72
        self.assertEqual(gate.read(), UP)
        host.overlay_tick()
        self.assertEqual(self.pet.lens.mode, "preview")
        self.assertIs(self.pet.lens.first[1], RAW)
        self.assertEqual(gate.read(), UP)
        self.assertEqual(gate.read(), UP)
        host.overlay_tick()
        self.assertEqual(self.pet.lens.mode, "review")
        self.assertEqual(self.pet.lens.point, (320, 240))
        self.assertEqual(gate.read(), UP)
        self.assertEqual(gate.read(), (320, 240, 1))
        self.assertTrue(self.pet.active)
        self.assertEqual(self.pet.lens.mode, "dispatch")
        host.overlay_tick()
        self.assertIs(host.screen.show.call_args.args[0], RAW)
        self.pet.lens.lift = 0
        self.assertEqual(gate.read(), (320, 240, 0))
        self.assertFalse(self.pet.active)
        host.overlay_tick()
        self.assertIs(host.buffer, RAW)
        self.assertIsNotNone(host.visible_buffer)
        self.request.assert_not_called()

    def test_desktop_run_forwards_only_an_approved_touch(self):
        host = self.host()
        self.hold()
        host.overlay_tick()
        host.app = Mock()
        host.app.need_exit.return_value = False
        host.touch = Mock(spec=["read"])
        host.ending = host.wait_lift = host.error = False
        host.pressed = host.confirm = host.drag = None
        host.ui = Mock(settings=False)
        host.released = Mock(side_effect=lambda *args: setattr(host, "ending", True))
        events = iter([(230, 228, 1), UP, (543, 319, 1), UP, UP])

        def sample():
            if self.pet.lens.mode == "dispatch":
                self.pet.lens.lift = 0
            return next(events)

        host.touch.read.side_effect = sample
        with patch.object(main.pacing, "wait_input"):
            host.run()
        host.released.assert_called_once()
        self.assertEqual(host.released.call_args.args[:4], (320, 240, 0, 0))
        self.request.assert_not_called()

    def test_preview_rejects_changed_screen_and_timeout_drops_contact(self):
        host = self.host()
        self.hold()
        host.overlay_tick()
        self.touch(230, 228, 1)
        self.touch(*UP)
        host.output(b"R", bytes(len(RAW)))
        self.touch(543, 319, 1)
        self.assertEqual(self.touch(*UP), UP)
        self.assertIsNone(self.pet.lens.point)
        self.assertTrue(self.pet.active)
        self.touch(543, 200, 1)
        self.pet.lens.deadline = 0
        host.overlay_tick()
        self.assertFalse(self.pet.active)
        self.assertEqual(self.touch(120, 100, 1), UP)
        self.assertEqual(self.touch(*UP), UP)
        self.assertEqual(self.touch(120, 100, 1), (120, 100, 1))
        self.request.assert_not_called()

    def test_pump_does_not_replay_a_stale_touch(self):
        touch = Mock()
        touch.read.side_effect = [(94, 101, 1), (144, 122, 0)]
        gate = main.Gate(touch)
        gate.enabled, gate.blocked = True, False
        gate.intercept = lambda x, y, down: (x, y, down)
        with patch.object(main.time, "monotonic", return_value=5):
            gate.pump()
            self.assertTrue(gate.available())
        with patch.object(main.time, "monotonic", return_value=6):
            self.assertEqual(gate.read(), (144, 122, 0))


if __name__ == "__main__":
    unittest.main()
