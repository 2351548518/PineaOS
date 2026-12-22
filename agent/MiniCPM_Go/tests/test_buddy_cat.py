"""Companion picker, gesture and raster tests using only synthetic data."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
from test_pet import Clock, Desk, Pet
import buddy_cat as cat
from pet import art, COATS, REACTIONS, REACTION_TITLES, MEALS, sprite, portrait
from pet_lab import POSE_BY_EVENT
from PIL import Image, ImageDraw
from panel import font


class CatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pref = Path(tmp.name) / "pet-skin.json"
        self.progress = self.pref.with_name("pet.json")
        self.clock = Clock()
        self.pet = Pet(self.progress, self.clock)
        self.ui = Desk(self.pet)

    def press(self, x, y):
        self.ui.render()
        return self.ui.tap(x, y)

    def test_picker_and_all_reactions(self):
        self.press(280, 40)
        self.press(95, 182)
        self.assertEqual(self.pet.page_mode, "reactions")
        self.assertEqual(
            tuple(c[0] for c in COATS), ("榛果", "白露", "薄荷", "团子", "月薪喵", "奶娃")
        )
        self.assertEqual(len(REACTIONS), 16)
        for i, (label, *_) in enumerate(COATS):
            self.press(65 + 102 * i, 113)
            self.assertEqual(self.pet.data["skin"], i)
            self.assertEqual(cat.get_skin(self.pref, -1), i)
            self.assertEqual(Pet(self.progress).data["skin"], i)
        for i in (cat.CAT, cat.YUEXIN, cat.NAIWA):
            self.press(65 + 102 * i, 113)
            frames = []
            for j, (pose, _) in enumerate(REACTIONS):
                self.press(303 + j % 4 * 92, 189 + j // 4 * 60)
                self.assertEqual(self.pet.reaction, pose)
                self.clock.t += 1
                frames.append(self.ui.render().crop((18, 164, 248, 356)).tobytes())
            self.assertEqual(len(set(frames)), len(REACTIONS))
        self.assertEqual(self.pet.data["xp"], 0)
        self.press(515, 431)
        self.assertEqual(self.pet.page_mode, "home")
        self.assertEqual(self.pet.data["skin"], cat.NAIWA)
        self.press(85, 115)
        self.assertEqual(self.pet.data["skin"], 0)
        self.assertEqual(cat.get_skin(self.pref, -1), 0)

    def test_single_screen_controls_fit_with_cache(self):
        self.press(280, 40)
        self.press(95, 182)
        portrait.cache_clear()
        for i in range(len(COATS)):
            self.press(65 + 102 * i, 113)
            for pose, title in REACTIONS:
                self.assertLessEqual(
                    font(20).getlength(REACTION_TITLES.get(i, {}).get(pose, title)), 74
                )
        controls = [
            box
            for box, key in self.ui.actions
            if isinstance(key, str) and key.startswith(("pet:choose:", "pet:show:"))
        ]
        self.assertEqual(len(controls), len(COATS) + len(REACTIONS))
        for n, (l, t, r, b) in enumerate(controls):
            self.assertTrue(0 <= l < r < 640 and 0 <= t < b < 480)
            self.assertGreaterEqual(min(r - l, b - t), 48)
            for x, y, u, v in controls[:n]:
                self.assertTrue(r < x or u < l or b < y or v < t)
        self.assertEqual(portrait.cache_info().misses, len(COATS))
        self.assertEqual(portrait.cache_info().currsize, len(COATS))

    def test_new_pets_resume_with_progress_and_no_side_effects(self):
        self.pet.data.update(
            skin=2, food=43, xp=91, medals=3, energy=76, record=5, tasks=49, seen=8
        )
        self.pet._save()
        saved = dict(self.pet.data)
        for species in (cat.YUEXIN, cat.NAIWA):
            with self.subTest(species=species):
                self.assertTrue(cat.set_skin(self.pref, species))
                self.ui.render()
                self.assertEqual(self.pet.mood(), ("idle", cat.NAMES[species]))
                self.assertEqual(self.pet.data, dict(saved, skin=species))
                self.assertEqual(Pet(self.progress, self.clock).data, self.pet.data)
                self.assertEqual(json.loads(self.progress.read_bytes()), saved)
                self.assertEqual(json.loads(self.pref.read_bytes()), {"skin": species})
        self.assertEqual(
            sorted(p.name for p in self.pref.parent.iterdir()), ["pet-skin.json", "pet.json"]
        )

    def test_shortcut_and_personal_meals(self):
        for species in (cat.YUEXIN, cat.NAIWA):
            with self.subTest(species=species):
                p = Pet(clock=self.clock)
                ui = Desk(p)
                p.data.update(skin=species - 1)
                p.handle(ui, "pet:skin")
                self.assertEqual(p.data["skin"], species)
                p.handle(ui, "pet:feed")
                self.assertEqual(p.mood(), ("eat", MEALS[species] + "真香！"))
                self.assertEqual((p.data["food"], p.data["treats"], p.data["xp"]), (100, 1, 4))
                for size in ((38, 38), (44, 51), (160, 152), (164, 190), (70, 68), (143, 143)):
                    self.assertEqual(art(species, "idle", 0, 1, size).size, size)

    @unittest.skipUnless(
        (ROOT.parents[1] / "desktop/PineaDesk/app/buddy.py").is_file(), "Needs sibling PineaDesk"
    )
    def test_desktop_go_roundtrip_keeps_progress_offline(self):
        with patch.object(sys, "path", [*sys.path, str(ROOT.parents[1] / "desktop/PineaDesk/app")]):
            from buddy import Buddy
        self.pet.data.update(
            xp=71,
            treats=41,
            tasks=11,
            rounds=16,
            skin=3,
            food=90,
            energy=55,
            record=7,
            medals=410,
            seen=0,
            desk_total=90,
            focus_runs=16,
        )
        self.pet._save()
        saved = dict(self.pet.data)

        def forbidden(*args):
            self.fail("Choosing a companion must not start media or cloud requests")

        desk = Buddy(self.progress.parent, camera=forbidden, reply=forbidden, clock=self.clock)
        self.addCleanup(desk.leave)
        for first, second in ((4, 5), (5, 4), (3, 2)):
            desk.choose("open")
            desk.choose("skin" + str(first))
            desk.choose("close")
            desk.tick()
            self.assertEqual((desk.skin, desk.mode), (first, "off"))
            self.ui.goto("首页")
            self.press(279, 43)
            self.assertEqual(self.pet.data, dict(saved, skin=first))
            self.press(95, 182)
            self.press(65 + 102 * second, 113)
            self.assertEqual(self.pet.data, dict(saved, skin=second))
            self.assertEqual(Pet(self.progress, self.clock).data, self.pet.data)
            desk.leave()
            desk.tick()
            self.assertEqual((desk.skin, desk.mode), (second, "off"))
        self.assertFalse(desk.config.exists())

    def test_old_profile_and_parked_chat(self):
        self.progress.write_text('{"skin":2,"xp":27,"food":71}')
        p = Pet(self.progress, self.clock)
        self.assertEqual(p.data["skin"], 2)
        self.assertFalse(self.pref.exists())
        self.assertTrue(cat.set_skin(self.pref, 3))
        self.assertEqual(json.loads(self.pref.read_bytes()), {"skin": 3})
        self.assertEqual(json.loads(self.progress.read_bytes())["skin"], 2)
        p._save()  # parked UI still has the old skin
        self.assertEqual(cat.get_skin(self.pref, -1), 3)
        p.observe({"events": []})
        self.assertEqual(p.data["skin"], 3)
        self.assertEqual((p.data["xp"], p.data["food"]), (27, 71))
        self.assertEqual(Pet(self.progress, self.clock).data["skin"], 3)

    def test_bad_shared_preference(self):
        for value in (-1, len(COATS), "3", True, False, None, []):
            self.assertFalse(cat.set_skin(self.pref, value))
            self.pref.write_text(json.dumps({"skin": value}))
            self.assertEqual(cat.get_skin(self.pref, 1), 1)
        self.pref.write_bytes(b"\xff" * 150)
        self.assertEqual(cat.get_skin(self.pref, 1), 1)
        self.assertFalse(cat.set_skin(self.pref.parent / "missing" / "skin.json", 3))

    def test_legacy_pets_have_motion(self):
        for species in range(3):
            for pose, _ in REACTIONS:
                with self.subTest(species=species, pose=pose):
                    frames = [sprite(species, pose, i).tobytes() for i in range(8)]
                    self.assertGreater(len(set(frames)), 1)
                    self.assertNotEqual(
                        frames, [sprite(species, "idle", i).tobytes() for i in range(8)]
                    )

    def test_response_to_local_vision(self):
        for event, name in (
            ("wave", "wave"),
            ("palm", "highfive"),
            ("tilt", "tilt"),
            ("blink", "blink"),
            ("thumb", "nod"),
            ("smile", "heart"),
            ("heart", "heart"),
            ("cross", "hug"),
        ):
            self.assertEqual(POSE_BY_EVENT[event], name)
            self.assertIn(name, cat.POSES)

    def test_atlas_and_bounds(self):
        for pose in cat.POSES:
            for f in range(8):
                frame = cat._baked(pose, f)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.mode, "RGBA")
                self.assertEqual(frame.size, (95, 110))
                self.assertEqual(frame.tobytes(), cat.cat(pose, f).tobytes())
                left, top, right, bottom = (
                    frame.getchannel("A").point(lambda a: 255 if a > 160 else 0).getbbox()
                )
                self.assertGreater(min(left, top, 95 - right, 110 - bottom), 0, (pose, f))
        self.assertLessEqual(cat.cat.cache_info().currsize, 16)

    def test_fallback_and_sizes(self):
        with patch.object(cat, "_SHEET", self.pref):
            for raw in (b"", cat._signature() + b"short"):
                cat._offsets.cache_clear()
                cat.cat.cache_clear()
                self.addCleanup(cat._offsets.cache_clear)
                self.addCleanup(cat.cat.cache_clear)
                self.pref.write_bytes(raw)
                self.assertEqual(cat._offsets(), ())
                for size in ((95, 110), (42, 48), (76, 88), (164, 190)):
                    pic = art(cat.CAT, "tilt", 4, 4, size)
                    self.assertEqual(pic.size, size)
                    self.assertIsNotNone(pic.getbbox())

    def test_inventory(self):
        for name in ("app/app.yaml", "tools/deploy.py", "tools/install.py", "tools/remove.py"):
            manifest = (ROOT / name).read_text("utf8")
            self.assertIn("buddy_cat.py", manifest)
            self.assertIn("buddy_cat.rgbz", manifest)


def preview():
    out = ROOT / "docs"
    clock = Clock()
    p = Pet(clock=clock)
    p.data.update(theme=1, skin=3, xp=27)
    ui = Desk(p)
    ui.render()
    ui.tap(278, 40)
    ui.render().save(out / "cat-forest.png")
    ui.tap(100, 182)
    clock.t += 1
    ui.render().save(out / "cat-menu.png")
    reactions = (("idle", "看你"),) + REACTIONS + (("eat", "吃松子"), ("sleep", "小憩"))
    frames = []
    for phase in range(8):
        im = Image.new("RGB", (710, 460), "#F0F6FA")
        d = ImageDraw.Draw(im)
        for i, (pose, label) in enumerate(reactions):
            x, y = 10 + 140 * (i % 5), 10 + 150 * (i // 5)
            d.rounded_rectangle(
                (x, y, x + 130, y + 140),
                18,
                fill=("#D8F1EA", "#E2EAFE", "#FFE8D7", "#F4E4F6", "#DEF1F9")[(i * 3 + i // 5) % 5],
            )
            pic = cat.cat(pose, phase)
            im.paste(pic, (x + 17, y + 3), pic)
            d.text((x + 65, y + 122), label, font=font(17), anchor="mm", fill="#20394A")
        frames.append(im)
    frames[4].save(out / "cat-sheet.png")
    frames[0].save(
        out / "cat-actions.gif",
        save_all=True,
        append_images=frames[1:],
        duration=165,
        loop=0,
        optimize=False,
    )


if __name__ == "__main__":
    if "--preview" in sys.argv:
        sys.argv.remove("--preview")
        preview()
    unittest.main()
