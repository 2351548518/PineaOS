"""Play through the peekaboo state machine using synthetic vectors only."""

import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pet_peek as peek


def face(vector=(1.0, 0.0, 0.0), *, x=240, y=140, w=160, h=200):
    # Unknown faces receive score=0 when the SDK has no comparison gallery.
    return NS(x=x, y=y, w=w, h=h, score=0.0, feature=vector)


class FakeNet:
    """Intentional narrow interface without load/save/add/remove or a gallery."""

    def __init__(self):
        self.requests = 0
        self.exported = 0
        self.fail = False
        self.again = None

    def recognize(self, frame, threshold, overlap, comparison, features, crop):
        if crop:
            raise AssertionError("The game must never export face crops")
        self.requests += 1
        if self.fail:
            raise RuntimeError("synthetic failure")
        if features:
            self.exported += 1
            return self.again if self.again is not None else frame
        return [NS(x=f.x, y=f.y, w=f.w, h=f.h, score=f.score) for f in frame]


class PeekTests(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        self.net = FakeNet()
        self.factory = Mock(return_value=self.net)
        with patch.dict(sys.modules, {"maix": NS(nn=NS(FaceRecognizer=self.factory))}):
            self.game = peek.Engine("peek", clock=lambda: self.t)
        self.addCleanup(self.game.close)

    def play(self, *faces, n=1, dt=0.25):
        result = []
        for _ in range(n):
            self.t += dt
            row = self.game.step(faces)
            self.assertTrue(set(row) <= {"title", "detail", "action", "score", "bbox"})
            self.assertIs(type(row["score"]), int)
            self.assertIn(row["score"], (0, 1))
            if "bbox" in row:
                self.assertEqual(row["bbox"], [160, 80, 320, 320])
            result.append(row)
        return result

    def total(self, *faces, **kw):
        return sum(r["score"] for r in self.play(*faces, **kw))

    def start(self):
        self.assertEqual(self.total(face(), n=5), 0)
        self.assertEqual(self.game.phase, "hide")
        self.assertEqual(self.net.exported, 1)

    def hide(self):
        self.assertEqual(self.total(n=3), 0)
        self.assertEqual(self.game.phase, "seek")

    def test_models_are_fixed(self):
        self.assertEqual(peek.MODELS, {"peek": ("yolov8n_face",)})
        self.factory.assert_called_once_with(
            detect_model="/root/models/yolov8n_face.mud",
            feature_model="/root/models/insghtface_webface_r50.mud",
            dual_buff=False,
        )
        self.assertRaises(ValueError, peek.Engine, "other")
        for name in ("../bad", "other", "https://example.org/other", "/tmp/model", ""):
            self.assertRaises(ValueError, peek.Engine, "peek", name)

    def test_one_centered_face_for_one_second(self):
        for frame in ([], [face(x=0)], [face(x=510)], [face(w=15)], [face(), face()]):
            self.assertEqual(self.total(*frame, n=6), 0)
            self.assertEqual(self.game.phase, "ready")
        self.play(face(), n=4)
        self.play(face(), face())
        self.play(face(), n=4)
        self.assertEqual(self.net.exported, 0)
        self.play(face())
        self.assertEqual(self.net.exported, 1)
        self.assertEqual(self.game.phase, "hide")

    def test_frame_gap_never_counts_as_holding_or_hiding(self):
        self.play(face(), n=3)
        self.play(face(), dt=4)
        self.assertEqual(self.game.phase, "ready")
        self.play(face(), n=4)
        self.play(n=2)
        self.play(dt=3)
        self.assertEqual(self.game.phase, "hide")

    def test_invalid_vectors_and_second_pass_crowd_fail_closed(self):
        for item in ((), (0.0, 0.0), (1.0, math.nan), (math.inf, 0.0), (1.0,) * 4097):
            self.assertEqual(self.total(face(item), n=5), 0)
            self.assertIsNone(self.game._reference)
            self.assertEqual(self.game.phase, "ready")
        self.net.again = [face(), face()]
        self.play(face(), n=5)
        self.assertIsNone(self.game._reference)
        self.assertEqual(self.game.phase, "ready")

    def test_no_score_without_actual_absence(self):
        self.start()
        self.assertEqual(self.total(face(), n=12), 0)
        self.play(n=2)
        self.play(face(), face())
        self.play(n=2)
        self.play(face(x=0), n=4)
        self.assertEqual(self.total(face(), n=12), 0)
        self.assertEqual(self.game.phase, "hide")
        self.assertEqual(self.net.exported, 1)

    def test_independent_matches_and_no_reenrollment(self):
        self.start()
        ref = self.game._reference
        self.hide()
        for raw in (
            (0.0, 1.0, 0.0),
            (-1.0, 0.0, 0.0),
            (0.6, 0.8, 0.0),
            (1.0,),
            (math.nan, 0.0, 0.0),
        ):
            self.assertEqual(self.total(face(raw), n=3), 0)
            self.assertIs(self.game._reference, ref)
            self.assertEqual(self.game.phase, "seek")
        self.assertEqual(self.total(face()), 0)
        before = self.net.exported
        self.assertEqual(self.total(face(), face(), n=4), 0)
        self.assertEqual(self.net.exported, before)
        self.assertEqual(self.total(face()), 0)
        self.assertEqual(self.total(face((4.0, 0.0, 0.0)), n=10), 1)
        self.assertIs(self.game._reference, ref)

    def test_three_rounds_clear_memory_and_stop_inference(self):
        self.start()
        ref = self.game._reference
        for _ in range(3):
            self.hide()
            self.assertEqual(self.total(face(), n=3), 1)
        self.assertEqual(self.game.phase, "done")
        self.assertIsNone(self.game._reference)
        self.assertFalse(any(ref))
        self.assertIsNone(self.game._net)
        before = self.net.requests
        self.assertEqual(self.total(face(), n=5), 0)
        self.assertEqual(self.net.requests, before)

    def test_close_releases_early_and_idempotently(self):
        self.start()
        ref = self.game._reference
        self.game.close()
        self.game.close()
        self.assertFalse(any(ref))
        self.assertIsNone(self.game._reference)
        self.assertIsNone(self.game._net)
        self.assertRaises(RuntimeError, self.game.step, ())

    def test_inference_error_releases(self):
        self.start()
        ref = self.game._reference
        self.net.fail = True
        self.assertRaises(RuntimeError, self.game.step, ())
        self.assertFalse(any(ref))
        self.assertIsNone(self.game._net)
        self.assertEqual(self.game.phase, "closed")


if __name__ == "__main__":
    unittest.main()
