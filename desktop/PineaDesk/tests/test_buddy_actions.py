"""Offline avatar choice and animation tests. No hardware or user profiles."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
from test_buddy import Fixture
import buddy
import buddy_io
import buddy_ui
import buddy_cat


class BuddyActions(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        state = patch.object(buddy, "STATE", self.base)
        state.start()
        self.addCleanup(state.stop)
        self.f = Fixture(self.base)
        self.pet = self.f.current
        self.addCleanup(self.pet.leave)
        self.header = Image.new("RGB", (640, 122), "#A5D8E2")

    def start(self):
        self.pet.choose("local")
        self.f.step()
        self.assertEqual(self.pet.status, "on")

    def test_direct_six_way_choice_while_offline(self):
        profile = self.base / "pet.json"
        buddy_io.save(profile, {"skin": 2, "xp": 73, "treats": 17, "quiet": True})
        original = profile.read_bytes()
        self.pet.refresh_pet()
        self.assertEqual(self.pet.skin, 2)
        self.f.tap(419, 58)
        for skin in (4, 3, 1, 0, 5, 2, 3):
            self.f.tap(194 + 59 * skin, 45)
            self.assertTrue(self.pet.opened)
            self.assertEqual(self.pet.skin, skin)
            self.assertEqual(self.f.create().skin, skin)
            self.assertEqual(profile.read_bytes(), original)
        self.f.tap(572, 45)
        self.assertFalse(self.pet.opened)
        self.assertEqual(self.pet.mode, "off")
        self.assertEqual(self.f.cameras, [])
        self.assertEqual(self.f.replies, [])
        self.assertFalse(self.pet.config.exists())

    def test_cancel_contact_or_failed_write_preserves_choice(self):
        self.start()
        self.f.tap(419, 58)
        old = self.pet.sensor
        self.pet.intercept(486, 45, True)
        self.pet.intercept(486, 425, True)
        self.pet.intercept(486, 425, False)
        self.assertEqual(self.pet.skin, 0)
        with patch.object(buddy_cat, "set_skin", return_value=False):
            self.f.tap(486, 45)
        self.assertTrue(self.pet.skin_error)
        self.assertEqual(self.pet.skin, 0)
        self.f.tap(486, 45)
        self.assertFalse(self.pet.skin_error)
        self.assertEqual(self.pet.skin, 5)
        self.assertIs(old, self.pet.sensor)
        self.assertEqual(self.pet.mode, "local")
        self.assertEqual(self.pet.budget.remaining(), 120)

    def test_handoff_picks_up_go_choice_even_when_paused(self):
        self.pet.leave()
        self.assertTrue(buddy_cat.set_skin(self.base / "pet-skin.json", 3))
        with patch.object(self.pet, "refresh_pet", wraps=self.pet.refresh_pet) as reload_pet:
            for _ in range(8):
                self.f.step(0.1)
            reload_pet.assert_called_once()
        self.assertEqual(self.pet.skin, 3)
        self.assertEqual(self.f.cameras, [])
        for invalid in (b'{"skin":true}', b'{"skin":6}', b'bad'):
            (self.base / "pet-skin.json").write_bytes(invalid)
            buddy_io.save(self.base / "pet.json", {"skin": 2})
            self.assertEqual(self.f.create().skin, 2)

    def test_repeat_touch_cycles_local_poses(self):
        self.start()
        for pose, _ in buddy.PATS:
            self.f.tap(285, 58)
            self.assertEqual(self.pet.animation(self.f.clock())[0], pose)
            self.f.step(0.46)
            self.assertEqual(self.pet.animation(self.f.clock())[0], pose)
        self.f.step(5)
        self.f.tap(285, 58)
        self.assertEqual(self.pet.pose, "tilt")
        self.assertFalse(self.f.replies)
        self.assertFalse((self.base / "buddy-points.json").exists())
        self.pet.intercept(280, 55, True)
        self.f.step(0.8)
        self.pet.intercept(280, 55, False)
        self.assertTrue(self.pet.lens_request)

    def test_gesture_routes_and_object_coverage(self):
        self.start()
        self.assertEqual(set(buddy.LOCAL), set(buddy.REACTION))
        for event, pose in (
            ("palm", "highfive"),
            ("victory", "dance"),
            ("wave", "wave"),
            ("ok", "nod"),
            ("point", "tilt"),
            ("thumb", "heart"),
            ("fist", "hug"),
            ("laptop", "stretch"),
            ("dog", "surprise"),
        ):
            self.f.step(10, event)
            self.assertEqual(self.pet.animation(self.f.clock())[0], pose)
            self.f.step(1.2)
            self.assertEqual(self.pet.animation(self.f.clock()), ("idle", 0))
        self.assertFalse(self.f.replies)

    def test_idle_cost_is_bounded_and_duplicate_frames_are_free(self):
        self.start()
        self.pet.idle_due = self.f.clock() + 6
        with (
            patch.object(buddy.random, "uniform", return_value=6),
            patch.object(buddy.random, "choice", return_value="wave"),
        ):
            changes = 0
            poses = set()
            for _ in range(400):
                self.f.step(0.05)
                if self.pet.picture(self.header) is not None:
                    changes += 1
                poses.add(self.pet.animation(self.f.clock())[0])
                self.assertIsNone(self.pet.picture(self.header))
        self.assertEqual(poses, {"idle", "blink", "wave"})
        self.assertLessEqual(changes, 18)
        self.assertEqual(self.f.replies, [])
        self.assertFalse((self.base / "buddy-points.json").exists())

    def test_shared_cat_in_three_reference_poses(self):
        self.start()
        self.pet.skin = 3
        poses = ("idle", "angry", "tilt")
        products = []
        for pose in poses:
            frame = buddy_ui._pet(3, pose, 4)
            self.assertEqual(frame.size, (95, 110))
            self.assertEqual(frame.mode, "RGBA")
            self.assertEqual(frame.tobytes(), buddy_cat.cat(pose, 4, size=(95, 110)).tobytes())
            products.append(frame.tobytes())
        self.assertEqual(len(set(products)), len(poses))

    def test_additional_poses_animate_each_species(self):
        for skin in range(6):
            for pose in set(buddy.REACTION.values()) | {a for a, _ in buddy.PATS} | {"blink"}:
                with self.subTest(skin=skin, pose=pose):
                    distinct = {buddy_ui._pet(skin, pose, i).tobytes() for i in (0, 2, 4, 7)}
                    self.assertGreater(len(distinct), 1)
        self.assertLessEqual(buddy_ui._pet.cache_info().currsize, 12)
        self.assertLessEqual(buddy_ui._avatar.cache_info().currsize, 6)

    def test_panel_avatars_do_not_cover_camera_or_modes(self):
        def panel(skin):
            return buddy_ui.render(
                self.header,
                status="on",
                cloud=True,
                opened=True,
                message="",
                source="local",
                pose="idle",
                frame=0,
                skin=skin,
                quota=4,
                preview=bytes(192 * 144 * 3),
            )

        a = panel(0)
        b = panel(3)
        bounds = ImageChops.difference(a, b).getbbox()
        self.assertIsNotNone(bounds)
        self.assertGreaterEqual(bounds[0], 23)
        self.assertLess(bounds[2], 529)
        self.assertLess(bounds[3], 79)
        self.assertEqual(buddy_ui.hit(371, 45, True), "skin3")
        self.assertEqual(buddy_ui.hit(430, 45, True), "skin4")
        self.assertEqual(buddy_ui.hit(487, 45, True), "skin5")
        self.assertEqual(buddy_ui.hit(487, 45, False), "open")


if __name__ == "__main__":
    unittest.main()
