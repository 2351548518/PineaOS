"""Headless tests for the local exploration games. No MaixPy or camera required."""

from pathlib import Path
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pet_world as p

try:
    import numpy as np
except ImportError:
    np = None


def detection(idx, conf=0.92, x=250, y=120, w=60, h=40, **attrs):
    return Obj(class_id=idx, score=conf, x=x, y=y, w=w, h=h, **attrs)


def code(text):
    return Obj(
        payload=lambda: text, corners=lambda: [[2, 3], [14, 3], [14, 16], [2, 16]], id=lambda: 42
    )


class Games(unittest.TestCase):
    def setUp(self):
        self.frame = Mock()
        self.frame.crop.return_value = self.frame
        self.frame.resize.return_value = self.frame
        self.net = Mock()
        self.net.detect.return_value = []
        self.nn = Obj(
            **{
                name: Mock(return_value=self.net)
                for name in "YOLO11 YOLOv5 YOLOv8 YOLO26 YOLOWorld Classifier PP_OCR MixFormerV2 NN "
                "DepthAnything YOLO26Depth SelfLearnClassifier".split()
            }
        )
        self.image = Obj(ApriltagFamilies=Obj(TAG36H11=7), Format=Obj(FMT_GRAYSCALE=8))
        self.tensor = Obj(DType=Obj(UINT8=1), tensor_to_numpy_float32=lambda depth, copy: depth)
        self.maix = Obj(nn=self.nn, image=self.image, tensor=self.tensor)
        modules = patch.dict(sys.modules, {"maix": self.maix})
        modules.start()
        self.addCleanup(modules.stop)

    def engine(self, mode, model=None):
        if mode == "world":
            self.net.labels = ["person", "bicycle", "car", "motorcycle"]
        elif mode == "cat":
            self.net.labels = ["cat"]
        game = p.Engine(mode, model)
        self.addCleanup(game.close)
        return game

    def rows(self, game, count):
        data = [game.step(self.frame) for _ in range(count)]
        for row in data:
            self.assertIs(type(row["score"]), int)
            self.assertIn(row["score"], (0, 1))
            self.assertIn(row["action"], ("busy", "done", "joy", "idle", "play"))
            self.assertLessEqual(len(row["title"]), 32)
            self.assertLessEqual(len(row["detail"]), 40)
            if "bbox" in row:
                x, y, w, h = row["bbox"]
                self.assertTrue(0 <= x < x + w <= 640 and 0 <= y < y + h <= 480)
            for x, y in row.get("points", []):
                self.assertTrue(0 <= x <= 639 and 0 <= y <= 479)
        return data

    def scores(self, game, count):
        return [row["score"] for row in self.rows(game, count)]

    def test_allowlist_and_close(self):
        self.assertEqual(set(p.MODES), set(p.MODELS))
        for mode, variants in p.MODELS.items():
            for variant in variants or (None,):
                with self.subTest(mode=mode, variant=variant):
                    game = self.engine(mode, variant)
                    self.assertEqual(game.model, variant)
                    game.close()
                    game.close()
                    self.assertRaises(RuntimeError, game.step, self.frame)
        for invalid in ("/tmp/bad.mud", "../bad.mud", "https://example.org/net.mud", "yolo11n.mud"):
            self.assertRaises(ValueError, p.Engine, "color", invalid)
            self.assertRaises(ValueError, p.Engine, "guess", invalid)
        self.assertRaises(ValueError, p.Engine, "_scan")
        self.assertEqual(self.engine("depth").model, "yolo26n_depth_640x480.mud")

    def test_hunt_requires_stability_and_collects_once(self):
        game = self.engine("hunt")
        self.net.detect.return_value = [detection(41)]
        self.assertEqual(self.scores(game, 2), [0, 0])
        self.net.detect.return_value = [detection(0)]
        self.assertEqual(self.scores(game, 1), [0])
        for k in (41, 76, 64):
            self.net.detect.return_value = [detection(k)]
            self.assertEqual(self.scores(game, 5), [0, 0, 1, 0, 0])
        self.assertEqual(self.rows(game, 1)[0]["action"], "done")

    def test_color_sequence_not_repetition(self):
        game = self.engine("color")
        for rgb in (
            (233, 8, 4),
            (240, 239, 8),
            (4, 235, 14),
            (15, 5, 244),
            (180, 5, 210),
            (245, 115, 4),
        ):
            self.frame.get_pixel.return_value = rgb
            self.assertEqual(self.scores(game, 4), [0, 0, 1, 0])
        self.assertEqual(self.rows(game, 1)[0]["action"], "done")

    def test_count_excludes_people(self):
        game = self.engine("count")
        self.net.detect.return_value = [
            detection(0),
            detection(39),
            detection(39),
            detection(67, 0.13),
        ]
        out = self.rows(game, 3)[-1]
        self.assertIn("瓶子 × 2", out["title"])
        self.assertIn("合计 2", out["detail"])
        self.assertEqual(out["score"], 1)

    def test_guess_and_segment(self):
        game = self.engine("guess")
        self.net.labels = ["coffee mug"]
        self.net.classify.return_value = [(0, 0.87)]
        self.assertIn("马克杯", self.rows(game, 3)[-1]["title"])
        mask = object()
        self.net.detect.return_value = [
            detection(41, seg_mask=mask),
            detection(0, seg_mask=object()),
        ]
        row = self.rows(self.engine("segment"), 1)[0]
        self.assertIs(row["preview"], self.frame)
        self.net.draw_seg_mask.assert_called_once_with(self.frame, 250, 120, mask, threshold=127)

    def test_orientation_mapping_and_clipping(self):
        self.net.detect.return_value = [
            detection(0, angle=0.25, get_obb_points=lambda: [-6, 10, 220, 0, 700, 260, 110, 500])
        ]
        row = self.rows(self.engine("obb"), 1)[0]
        self.assertIn("飞机", row["title"])
        self.assertIn("45°", row["title"])
        self.assertEqual(row["bbox"], [0, 0, 640, 480])

    def test_ocr_only_releases_card_words(self):
        game = self.engine("ocr")
        raw = "HELLO-SAMPLE-PASS-1234"
        o = Obj(box=Obj(to_list=lambda: [5, 5, 90, 5, 90, 50, 5, 50]), char_str=lambda: raw)
        self.net.detect.return_value = [o]
        hidden = self.rows(game, 2)
        self.assertNotIn(raw, repr(hidden))
        self.assertTrue(all("发现文字" in row["title"] for row in hidden))
        self.assertNotIn(raw, repr(vars(game)))
        o.char_str = lambda: "hello"
        rows = self.rows(game, 3)
        self.assertIn("HELLO", rows[1]["title"])
        self.assertEqual([row["score"] for row in rows], [0, 1, 0])

    def test_scanners_hide_payload_and_map_corners(self):
        for mode, method, factor in (
            ("qr", "find_qrcodes", 2),
            ("barcode", "find_barcodes", 1),
            ("tag", "find_apriltags", 4),
        ):
            game = self.engine(mode)
            src = "WIFI:T:WPA;S:example;P:synth;;"
            getattr(self.frame, method).return_value = [code(src)]
            row = self.rows(game, 1)[0]
            self.assertNotIn("synth", repr((row, vars(game))))
            self.assertEqual(row["points"][0], [2 * factor, 3 * factor])
            self.assertEqual(row["score"], 1)
            self.assertEqual(self.scores(game, 2), [0, 0])

    def test_npu_qr_uses_crop_and_only_credits_decoded_code(self):
        game = self.engine("qr_npu")
        self.net.detect.return_value = [detection(0)]
        self.frame.find_qrcodes.return_value = []
        self.assertEqual(self.scores(game, 1), [0])
        self.frame.find_qrcodes.return_value = [code("https://example.org/synth")]
        row = self.rows(game, 1)[0]
        self.assertEqual(row["points"][0], [240, 111])
        self.assertEqual(row["score"], 1)
        self.assertNotIn("example", repr((row, vars(game))))
        self.assertIn("网址", row["title"])

    def test_tracking_relocks_after_loss(self):
        with patch.object(p.time, "monotonic", return_value=100) as clock:
            game = self.engine("track")
            self.assertEqual(self.scores(game, 1), [0])
            self.net.init.assert_not_called()
            clock.return_value = 103
            self.assertEqual(self.scores(game, 1), [0])
            self.net.init.assert_called_once()
            self.net.track.return_value = detection(0, x=64)
            self.assertEqual(self.scores(game, 3), [0, 1, 0])
            self.net.track.return_value = detection(0, 0.1)
            self.assertEqual(self.scores(game, 6), [0] * 6)
            self.assertFalse(game.locked)
            self.assertEqual(self.scores(game, 1), [0])
            clock.return_value = 106
            self.assertEqual(self.scores(game, 1), [0])
            self.assertEqual(self.net.init.call_count, 2)

    def test_world_ignores_one_warmup_inference_per_process(self):
        for mode in ("world", "cat"):
            game = self.engine(mode)
            self.net.detect.reset_mock()
            self.net.detect.side_effect = [[detection(0)] * 14, [], [detection(0)]]
            first, second = self.rows(game, 2)
            self.assertEqual(self.net.detect.call_count, 3)
            self.assertEqual(first["score"], 0)
            if mode == "world":
                self.assertIn("0 人", first["title"])
                self.assertIn("1 人", second["title"])
            else:
                self.assertNotIn("bbox", first)
                self.assertIn("bbox", second)

    def test_world_counts_only_no_identity_or_boxes(self):
        game = self.engine("world")
        for qty in (1, 2, 3):
            self.net.detect.return_value = [detection(0)] * qty + [detection(1), detection(3)]
            rows = self.rows(game, 4)
            self.assertNotIn("bbox", rows[-1])
            self.assertIn(f"{qty} 人", rows[-1]["title"])
            self.assertEqual([r["score"] for r in rows], [0, 0, 1, 0])
        self.net.labels = ["other"]
        self.assertRaises(ValueError, p.Engine, "world")
        self.assertRaises(ValueError, p.Engine, "cat")
        self.net.detect.return_value = [detection(0, x=-10)]
        self.assertEqual(self.scores(self.engine("cat"), 4), [0, 0, 1, 0])

    def test_memory_requires_removal_and_return(self):
        game = self.engine("memory")
        self.rows(game, 1)
        self.net.add_class.assert_not_called()
        game.started -= 3
        self.rows(game, 1)
        self.net.add_class.assert_called_once()
        self.net.classify.return_value = [(0, 1.0)]
        self.assertEqual(self.scores(game, 12), [0] * 12)
        self.net.classify.return_value = [(0, 13.0)]
        self.assertEqual(self.scores(game, 5), [0] * 5)
        self.assertEqual(game.turn, 2)
        self.net.classify.return_value = [(0, 2.0)]
        self.assertEqual(self.scores(game, 4), [0, 0, 1, 0])
        self.net.clear.assert_called_once()
        self.net.save.assert_not_called()

    def test_depth_consistent_color_for_near_objects(self):
        if np is None:
            self.skipTest("NumPy not installed")
        for model in p.MODELS["depth"]:
            raw = np.ones((1, 1, 480, 640), dtype=np.float32)
            raw[0, 0, 140:340, 180:460] = 0.25 if model.startswith("yolo") else 2.0
            self.net.get_depth.return_value = raw
            self.image.cv2image = lambda array, **kwargs: array.copy()
            row = self.rows(self.engine("depth", model), 1)[0]
            self.assertIn("偏近", row["title"])
            r, _, b = row["preview"][240, 320]
            self.assertGreater(r, b)

    def test_super_resolution_raw_tensor_and_output_ownership(self):
        if np is None:
            self.skipTest("NumPy not installed")
        self.net.inputs_info.return_value = [Obj(shape=[1, 192, 256, 1], dtype=1, name="input")]
        self.image.image2cv = lambda *a, **k: np.zeros((192, 256), np.uint8)
        self.image.cv2image = lambda array, **kwargs: array.copy()
        self.tensor.tensor_from_numpy_uint8 = lambda data, **k: data
        self.tensor.Tensors = Mock()
        dst = np.full((1, 1, 480, 640), 65, np.uint8)
        self.tensor.tensor_to_numpy_uint8 = lambda *a, **k: dst
        out = Obj(dtype=lambda: 1, shape=lambda: list(dst.shape))

        class Batch(dict):
            def keys(self):
                return list(super().keys())

        self.net.forward.return_value = Batch(output=out)
        row = self.rows(self.engine("super"), 1)[0]
        dst.fill(0)
        self.assertEqual(row["preview"].shape, (480, 640, 3))
        self.assertEqual(row["preview"][44, 19, 2], 65)


if __name__ == "__main__":
    unittest.main()
