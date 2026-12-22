"""Exercise the real touch menu, bounded camera lifecycle and award persistence off device."""

import tempfile, os, sys, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel
from pet import Pet
from pet_local import metadata, SIZE
from pet_lab import GAMES, MODELS, ORDER, GROUPS, PAGE
import json


class Fake:
    def __init__(self, mode, model):
        self.closed = 0
        self.row = dict(
            title="和你击掌",
            detail="摊掌、握拳或比耶",
            action="play",
            score=1,
            bbox=[100, 90, 210, 290],
            points=[[200, 200], [900, 900]],
        )

    def poll(self, now):
        return json.loads(metadata(self.row, 13)), b"\x2b\x5d\x71" * (SIZE // 3)

    def close(self):
        self.closed += 1


class TestGarden(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "pet.json"
        self.p = Panel(lambda name: {"jobs": [], "events": [], "session": {"id": "1"}})
        self.p.pet = Pet(self.path)
        self.p.handle("pet:open")
        self.press("garden:open")
        self.lab = self.p.garden

    def press(self, key):
        self.p.render()
        (rect,) = [r for r, k in self.p.actions if k == key]
        l, t, r, b = rect
        return self.p.tap((l + r) // 2, (t + b) // 2)

    def open(self):
        self.press("garden:pick:hand")
        self.assertEqual(self.press("garden:run"), "garden:run")
        self.lab.start(self.p, Fake)
        self.lab.tick(self.p, 12.0)
        return self.lab.feed

    def test_all_modes_and_variants_reachable_without_camera(self):
        self.assertEqual(set(GAMES), set(ORDER))
        self.assertEqual(set(GAMES), set(MODELS))
        self.assertEqual(len(GAMES), len(ORDER))
        visited = []
        for i, (_, keys, *rest) in enumerate(GROUPS):
            self.press("garden:tab:" + str(i))
            for mode in keys:
                self.press("garden:pick:" + mode)
                visited.append(mode)
                for model in MODELS[mode]:
                    self.assertEqual(self.lab.model, model)
                    if len(MODELS[mode]) > 1:
                        self.press("garden:variant")
                self.assertIsNone(self.lab.feed)
                self.press("garden:select")
        self.assertCountEqual(visited, ORDER)
        self.press("back")
        self.assertIsNone(self.p.garden)
        self.assertEqual(self.p.page, "宠物")

    def test_cached_frames_equal_full_repaint(self):
        feed = self.open()
        self.p.render()
        feed.row.update(score=0, points=[[101, 110], [56, 478]], bbox=[57, 231, 511, 244])
        self.lab.tick(self.p, 12.89)
        with patch.object(self.p, "header", side_effect=AssertionError("unexpected redraw")):
            incremental = self.p.render().tobytes()
        self.lab.painted = None
        self.assertEqual(incremental, self.p.render().tobytes())
        self.lab.finish(self.p)

    def test_score_once_and_no_image_persistence(self):
        feed = self.open()
        feed.row["score"] = 0
        self.lab.tick(self.p, 12.01)
        self.assertEqual(self.lab.score, 1)
        self.press("garden:lines")
        self.assertFalse(self.lab.guides)
        self.press("garden:stop")
        self.lab.finish(self.p)
        self.assertEqual(feed.closed, 1)
        self.assertIsNone(self.lab.raw)
        self.assertEqual(self.lab.row, {})
        data = Pet(self.path).data
        self.assertEqual((data["xp"], data["medals"]), (1, 1))
        self.assertNotIn("title", self.path.read_text())
        self.press("garden:again")
        self.assertIsNone(self.lab.feed)

    def test_peek_stops_on_third_win_and_requires_new_start(self):
        self.press("garden:pick:peek")
        self.assertIsNone(self.lab.feed)
        self.assertEqual(self.press("garden:run"), "garden:run")
        self.lab.start(self.p, Fake)
        feed = self.lab.feed
        for t in (1, 3, 5):
            self.lab.tick(self.p, t)
        self.assertEqual(feed.closed, 1)
        self.assertIsNone(self.lab.raw)
        self.assertEqual(self.lab.score, 3)
        self.press("garden:again")
        self.assertIsNone(self.lab.feed)
        self.assertEqual(self.lab.stage, "ready")

    def test_reward_bursts(self):
        self.open()
        self.lab.tick(self.p, 12.35)
        self.assertEqual(self.lab.score, 2)
        self.lab.finish(self.p)

    def test_timeout_and_award_limit(self):
        feed = self.open()
        for t in range(13, 50):
            self.lab.tick(self.p, t)
        self.assertEqual(self.lab.score, 12)
        self.lab.tick(self.p, 102)
        self.assertEqual(self.lab.stage, "result")
        self.assertEqual(feed.closed, 1)

    def test_error_and_clean_retry(self):
        feed = self.open()
        with patch.object(feed, "poll", side_effect=TimeoutError()):
            self.assertTrue(self.lab.tick(self.p, 13))
        self.assertEqual(feed.closed, 1)
        self.assertTrue(self.lab.notice)
        self.press("garden:again")
        self.lab.start(self.p, Fake)
        self.assertEqual(self.lab.score, 0)
        self.press("back")
        self.assertIsNone(self.lab.feed)

    def test_home_closes_feed(self):
        feed = self.open()
        self.press("首页")
        self.assertEqual((feed.closed, self.p.page), (1, "首页"))

    def test_voice_blocks_camera(self):
        self.press("garden:pick:hand")
        self.p.background_seconds = 9
        with self.assertRaises(ValueError):
            self.lab.start(self.p, Fake)
        self.assertIsNone(self.lab.feed)

    def test_mirror_metadata_limits(self):
        row = Fake("hand", None).row
        row["points"] = [[915, -100]] * 900
        packet = metadata(row, 3)
        self.assertLess(len(packet), 4096)
        self.assertEqual(json.loads(packet)["points"], [[639, 0]] * 32)


if __name__ == "__main__":
    if sys.argv[1:] == ["--preview"]:
        case = TestGarden()
        case.setUp()
        p = case.p
        out = ROOT / "build/pet-preview"
        out.mkdir(exist_ok=True, parents=True)
        p.render().save(out / "menu.png")
        case.press("garden:pick:peek")
        p.render().save(out / "peek.png")
        case.press("garden:select")
        case.press("garden:pick:hand")
        p.render().save(out / "hand.png")
        case.lab.start(p, Fake)
        case.lab.tick(p, 12)
        p.render().save(out / "live.png")
        case.press("garden:stop")
        p.render().save(out / "result.png")
        case.doCleanups()
    else:
        unittest.main()
