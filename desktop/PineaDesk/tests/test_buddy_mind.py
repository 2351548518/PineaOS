"""Local-only tests with synthetic profiles, dates, and events."""

from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_mind as bm
from buddy_io import read, save


class Clocks:
    def __init__(self):
        self.mono = 20.0
        self.epoch = time.mktime((2026, 1, 3, 14, 0, 0, 0, 0, -1))

    def advance(self, seconds):
        self.mono += seconds
        self.epoch += seconds

    def now(self):
        return self.mono

    def wall(self):
        return self.epoch


class MindTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.go = self.base / "pet.json"
        self.clock = Clocks()
        self.advance = self.clock.advance
        self.mind = self.restore()

    def restore(self):
        return bm.Mind(self.base, clock=self.clock.now, wall=self.clock.wall)

    def test_personalities_and_idle_prompts_are_distinct_without_writes(self):
        first = []
        for skin in range(6):
            mind = self.restore()
            mind.select(skin)
            self.advance(179)
            self.assertIsNone(mind.proactive())
            self.advance(1)
            event, pose, line = mind.proactive()
            first.append(line)
            self.assertEqual(event, "proactive")
            self.assertTrue(6 <= len(line) <= 14)
            self.assertTrue(pose)
            self.assertTrue(mind.flush())
        self.assertEqual(len(set(first)), 6)
        self.assertIn("摸鱼", first[4])
        self.assertIn("花", first[5])
        self.assertEqual(list(self.base.iterdir()), [])

    def test_bounded_idle_fast_path_no_catchup_and_two_unanswered_cap(self):
        m = self.mind
        with (
            patch.object(bm, "read", side_effect=AssertionError),
            patch.object(bm, "save", side_effect=AssertionError),
            patch.object(m, "wall", side_effect=AssertionError),
        ):
            for _ in range(4000):
                self.assertIsNone(m.proactive())
        self.advance(3600)
        self.assertIsNone(m.proactive())
        self.advance(180)
        first = m.proactive()
        self.assertIsNotNone(first)
        self.advance(899)
        self.assertIsNone(m.proactive())
        self.advance(1)
        second = m.proactive()
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)
        self.advance(900)
        self.assertIsNone(m.proactive())
        m.observe("pat")
        self.advance(60)
        self.assertIsNotNone(m.proactive())

    def test_sleep_snooze_hidden_quiet_and_unset_rtc_mute_proactive(self):
        for go in (
            {"quiet": True},
            {"rest": int(self.clock.wall()) + 10000},
            {"visible": False},
            {"until": int(self.clock.wall()) + 10000},
        ):
            save(self.go, go)
            m = self.restore()
            self.advance(180)
            self.assertTrue(m.summary()["quiet"])
            self.assertIsNone(m.proactive())
        save(self.go, {})
        for hour in (22, 23, 0, 6):
            self.clock.epoch = time.mktime((2026, 1, 3, hour, 0, 0, 0, 0, -1))
            m = self.restore()
            self.advance(180)
            self.assertEqual(m.summary()["mood"], "困倦")
            self.assertTrue(m.summary()["quiet"])
            self.assertIsNone(m.proactive())
        self.clock.epoch = 0
        m = self.restore()
        m.observe("hug")
        self.advance(180)
        self.assertIsNone(m.proactive())
        self.assertEqual(m.summary()["days"], 0)

    def test_scene_hint_ephemeral_never_credited_or_persisted(self):
        for event, delay, clear, expected in (
            ("keyboard", 30, False, True),
            ("keyboard", 130, False, False),
            ("keyboard", 30, True, False),
        ):
            m = self.restore()
            self.advance(180)
            m.observe(event)
            self.assertEqual(m.summary()["mood"], "好奇")
            if clear:
                m.clear_scene()
            self.advance(delay)
            self.assertEqual("爪子" in m.proactive()[2], expected)
            self.assertEqual(m.summary()["count"], 0)
            self.assertTrue(m.flush())
        self.assertEqual(list(self.base.iterdir()), [])

    def test_face_or_untrusted_events_do_not_change_any_state(self):
        m = self.mind
        before = m.context(), m.summary()
        for event in (
            "face",
            "smile",
            "scene",
            "proactive",
            "my secret",
            "pet:move",
            {"name": "private"},
            ["wave"],
            b"hello",
            None,
        ):
            m.observe(event)
        self.assertEqual((m.context(), m.summary()), before)
        self.assertTrue(m.flush())
        self.assertEqual(list(self.base.iterdir()), [])

    def test_mood_decay_and_reassurance(self):
        m = self.mind
        m.observe("victory")
        self.assertEqual(m.summary()["mood"], "兴奋")
        self.advance(180)
        self.assertEqual(m.summary()["mood"], "开心")
        self.advance(720)
        self.assertEqual(m.summary()["mood"], "平静")
        for _ in range(4):
            m.observe("pat")
            self.advance(0.42)
        self.assertEqual(m.summary()["mood"], "委屈")
        self.assertEqual(m.summary()["count"], 2)
        m.observe("hug")
        self.assertEqual(m.summary()["mood"], "开心")
        self.advance(4)
        m.observe("point")
        self.assertEqual(m.summary()["mood"], "好奇")
        self.advance(241)
        self.assertEqual(m.summary()["mood"], "平静")

    def test_shared_go_level_and_direct_memory_are_separate(self):
        save(
            self.go,
            {
                "skin": 1,
                "xp": 153,
                "energy": 10,
                "food": 82,
                "treats": 31,
                "seen": 132,
                "secret": "ignored text",
            },
        )
        unchanged = self.go.read_bytes()
        m = self.mind
        for i in range(6):
            m.select(i)
            self.assertEqual((m.summary()["level"], m.summary()["mood"]), (4, "困倦"))
            for _ in range(i + 1):
                m.observe("voice")
                self.advance(10)
        self.assertTrue(m.flush())
        self.assertLess(m.path.stat().st_size, 4096)
        for token in ("ignored", "secret", "xp", "voice", "energy", "treats"):
            self.assertNotIn(token, m.path.read_text())
        m = self.restore()
        for i in range(6):
            m.select(i)
            self.assertEqual(m.summary()["count"], i + 1)
        m.select(5)
        self.assertTrue(m.forget())
        m = self.restore()
        m.select(5)
        self.assertEqual(m.summary()["count"], 0)
        self.assertEqual(m.summary()["level"], 4)
        m.select(4)
        self.assertEqual(m.summary()["count"], 5)
        self.assertEqual(self.go.read_bytes(), unchanged)
        self.assertEqual(set(self.base.iterdir()), {self.go, m.path})

    def test_habit_requires_separate_days_and_adapts(self):
        m = self.mind
        m.select(5)
        for _ in range(20):
            m.observe("hug")
            self.advance(10)
        self.assertEqual(m.summary()["habit"], "还在熟悉")
        self.assertEqual(m.summary()["bond"], "玩伴")
        self.assertTrue(m.flush())
        self.advance(86400)
        m = self.restore()
        m.select(5)
        m.observe("hug")
        self.assertEqual(m.summary()["habit"], "午后抱抱")
        self.assertEqual(m.summary()["days"], 2)
        self.assertEqual(m.context(), dict(mood=1, bond=1, period=3, favorite=2))
        self.advance(180)
        self.assertEqual(m.proactive()[1], "hug")
        self.advance(86400)
        m.observe("wave")
        self.assertEqual(m.summary()["bond"], "挚友")
        self.advance(86400)
        m.observe("wave")
        self.assertEqual(m.context()["favorite"], 0)  # Tie
        self.advance(86400)
        m.observe("wave")
        self.assertEqual(m.summary()["habit"], "午后挥手")
        m.select(4)
        self.assertEqual(m.summary()["habit"], "还在熟悉")
        self.assertEqual(m.context(), dict(mood=0, bond=0, period=0, favorite=0))

    def test_growth_histograms_bounded_and_rollback_cannot_add_days(self):
        m = self.mind
        for _ in range(100):
            self.advance(86400)
            m.observe("fist")
        self.assertEqual(m.summary()["bond"], "默契")
        self.assertEqual(m.summary()["days"], 100)
        self.clock.epoch -= 2 * 86400
        self.advance(100)
        m.observe("palm")
        self.assertEqual(m.summary()["days"], 100)
        self.assertTrue(m.flush())
        record = read(m.path)["pets"][0]
        self.assertLess(max(record["periods"]), 32)
        self.assertLess(max(record["favorites"]), 32)
        self.assertEqual(self.restore().context()["favorite"], 5)

    def test_batched_saves_and_recovery_after_storage_failure(self):
        m = self.mind
        with patch.object(bm, "save", wraps=save) as writer:
            for _ in range(120):
                m.observe("wave")
                m.proactive()
                self.advance(0.5)
            writer.assert_not_called()
            m.proactive()
            writer.assert_called_once()
            self.assertTrue(m.flush())
            writer.assert_called_once()
        m.observe("pat")
        before = m.summary()
        with patch.object(bm, "save", side_effect=OSError("full")) as writer:
            self.assertFalse(m.forget())
            self.assertEqual(m.summary(), before)
            for _ in range(100):
                m.proactive()
            writer.assert_called_once()
        self.assertTrue(m.flush())
        self.assertEqual(self.restore().summary(), before)

    def test_bad_or_newer_memory_is_not_overwritten(self):
        for data in (b"invalid", b'{"v":2}', b" " * 4097, b'{"v":1,"pets":[1,2,3,4,5,6]}'):
            self.mind.path.write_bytes(data)
            m = self.restore()
            self.assertEqual(m.summary()["count"], 0)
            m.observe("pat")
            self.assertFalse(m.flush())
            self.assertFalse(m.forget())
            self.assertEqual(m.path.read_bytes(), data)
        self.mind.path.unlink()
        m = self.restore()
        m.observe("pat")
        self.assertTrue(m.flush())
        data = read(m.path)
        data["pets"][0]["mood"] = True
        save(m.path, data)
        self.assertFalse(self.restore().writable)

    def test_failed_forget_never_runs_in_the_background(self):
        m = self.mind
        m.observe("hug")
        self.assertTrue(m.flush())
        before = m.path.read_bytes()
        with patch.object(bm, "save", side_effect=OSError("busy")):
            self.assertFalse(m.forget())
        with patch.object(m, "flush", side_effect=AssertionError):
            self.advance(600)
            for _ in range(100):
                m.proactive()
        self.assertEqual(m.path.read_bytes(), before)
        self.assertEqual(m.summary()["count"], 1)

    def test_changing_companions_keeps_global_prompt_cooldown(self):
        m = self.mind
        self.advance(180)
        m.proactive()
        self.advance(900)
        m.proactive()
        m.select(5)
        self.advance(899)
        self.assertIsNone(m.proactive())
        self.advance(1)
        self.assertIn("花", m.proactive()[2])


if __name__ == "__main__":
    unittest.main()
