"""Offline NPU contract tests. Uses synthetic joints, never a model or a camera."""

import json
import math
import sys
import unittest
import weakref
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pet_vision as pet
import pet_face_probe


class Image:
    def __init__(self, width=640, height=480, fmt=1):
        self._w, self._h, self._fmt = width, height, fmt

    def width(self):
        return self._w

    def height(self):
        return self._h

    def format(self):
        return self._fmt

    def to_format(self, fmt):
        return Image(self._w, self._h, fmt)

    def draw_circle(self, *args):
        return self

    def draw_line(self, *args):
        return self


class Board:
    """A record of the calls that would have gone to the MaixPy bindings."""

    def __init__(self):
        self.loads, self.live, self.calls = [], [], []
        self.objs, self.face, self.happy = [], None, [(0, 0.92)]
        self.time, self.no_crop = 0.0, False
        nn = NS(
            **{
                name: self.make(name)
                for name in ("YOLOv8", "YOLO11", "HandLandmarks", "FaceLandmarks", "Classifier")
            }
        )
        self.maix = NS(
            nn=nn,
            image=NS(
                Format=NS(FMT_RGB888=1, FMT_GRAYSCALE=2),
                from_bytes=lambda w, h, fmt, pixels, copy: Image(w, h, fmt),
                Color=NS(from_rgb=lambda *rgb: rgb),
            ),
        )

    def make(self, name):
        board = self

        class Model:
            def __init__(self, **kw):
                board.loads.append((name, kw))
                board.live.append(weakref.ref(self))
                self.labels = ["happy", "neutral", "sad"]

            def detect(self, img, *args, **kw):
                board.calls.append((name, args, kw))
                if name == "FaceLandmarks":
                    return board.face
                return board.objs

            def crop_image(self, img, *args):
                board.calls.append(("crop", args, {}))
                return None if board.no_crop else Image(48, 48)

            def classify(self, img, **kw):
                board.calls.append(("classify", img.format(), kw))
                return board.happy

            def input_width(self):
                return 48

            def input_height(self):
                return 48

        return Model


def hand(kind, dx=0, mirror=False):
    p = [(300, 310), (269, 284), (246, 263), (232, 250), (223, 232)]
    up = {"palm": "1234", "point": "1", "victory": "12", "ok": "234"}.get(kind, "")
    for i, x in enumerate((261, 288, 315, 345), 1):
        if str(i) in up:
            p.extend([(x, 209), (x, 178), (x, 149), (x, 126)])
        else:
            p.extend([(x, 209), (x, 197), (x, 218), (x, 234)])
    if kind == "thumb":
        p[3], p[4] = (225, 199), (218, 155)
    if kind == "ok":
        p[4] = (257, 235)
    coords = [(640 - x if mirror else x) + dx for x, y in p]
    packed = [0] * 8
    for x, (_, y) in zip(coords, p):
        packed.extend([x, y, -77])
    return NS(points=packed, score=0.93, class_id=int(mirror))


def rocking_hand(degrees):
    obj = hand("palm")
    theta = math.radians(degrees)
    c, s = math.cos(theta), math.sin(theta)
    for i in range(8, len(obj.points), 3):
        x, y = obj.points[i] - 300, obj.points[i + 1] - 310
        obj.points[i : i + 2] = [round(300 + c * x - s * y), round(310 + s * x + c * y)]
    return obj


def pose(kind, mirror=False):
    p = [(-1, -1)] * 17
    p[5:7] = [(265, 205), (365, 205)]
    p[9:11] = {
        "raise": [(210, 108), (421, 316)],
        "both": [(210, 103), (410, 104)],
        "spread": [(125, 199), (511, 208)],
        "heart": [(295, 88), (330, 90)],
        "cross": [(380, 225), (246, 235)],
        "neutral": [(239, 330), (410, 330)],
        "missing": [(-1, -1), (410, 106)],
    }[kind]
    return NS(
        points=[v for x, y in p for v in (640 - x if mirror and x >= 0 else x, y)],
        score=0.95,
        x=110,
        y=50,
        w=410,
        h=448,
    )


def face(width=185, dx=0):
    return NS(
        x=320 - width // 2 + dx,
        y=90,
        w=width,
        h=256,
        score=0.93,
        points=[270 + dx, 180, 370 + dx, 180, 320 + dx, 210, 290 + dx, 252, 350 + dx, 252],
    )


def mesh(kind="neutral"):
    raw = [0] * (478 * 2)

    def pair(i, x, y):
        raw[i * 2 : i * 2 + 2] = [x, y]

    for i, x in ((0, 270), (6, 370)):
        ids = pet._FACE_IDX[i : i + 6]
        h = 1 if kind == "closed" else 6
        y = 220 if kind == "tilt" and i else 180
        pair(ids[0], x - 20, y)
        pair(ids[1], x + 20, y)
        for j, k in enumerate(ids[2:]):
            pair(k, x - 9 + (j // 2) * 18, y + (h if j % 2 else -h))
    pair(61, 275 if kind == "smile" else 288, 239 if kind == "smile" else 250)
    pair(291, 365 if kind == "smile" else 352, 239 if kind == "smile" else 250)
    pair(13, 320, 247)
    pair(14, 320, 284 if kind == "mouth" else 253)
    return NS(valid=True, points=raw)


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        patcher = patch.dict(sys.modules, {"maix": self.board.maix})
        patcher.start()
        self.addCleanup(patcher.stop)

    def engine(self, mode, model=None, **opts):
        e = pet.Engine(mode, model, clock=lambda: self.board.time, **opts)
        self.addCleanup(e.close)
        return e

    def frame(self, e, dt=0.16):
        self.board.time += dt
        out = e.step(Image())
        self.assertIn(out["score"], [0, 1])
        self.assertIs(type(out["score"]), int)
        self.assertTrue(0 < len(out["title"]) <= 12)
        self.assertTrue(0 < len(out["detail"]) <= 16)
        self.assertIn(out["action"], ("idle", "play", "joy", "eat", "done", "wake", "nap", "talk"))
        if "bbox" in out:
            x, y, w, h = out["bbox"]
            self.assertTrue(0 <= x < x + w <= 640 and 0 <= y < y + h <= 480)
            for a, b in out["points"]:
                self.assertTrue(0 <= a < 640 and 0 <= b < 480)
        json.dumps(out)
        return out

    def test_all_chains_and_release(self):
        for mode in pet.MODES:
            for model in pet.MODELS[mode]:
                self.board.loads.clear()
                e = self.engine(mode, model)
                self.assertEqual(self.board.loads[0][1]["model"], "/root/models/" + model + ".mud")
                self.assertEqual(
                    [key for key, _ in self.board.loads],
                    {
                        "hand": ["HandLandmarks"],
                        "pose": ["YOLOv8" if "v8" in model else "YOLO11"],
                        "face": ["YOLOv8" if "v8" in model else "YOLO11", "FaceLandmarks"],
                        "smile": [
                            "YOLOv8" if "v8" in model else "YOLO11",
                            "FaceLandmarks",
                            "Classifier",
                        ],
                    }[mode],
                )
                self.assertEqual(self.frame(e)["score"], 0)
                e.close()
                e.close()
                self.assertTrue(all(ref() is None for ref in self.board.live))
                with self.assertRaises(RuntimeError):
                    e.step(Image())

    def test_bad_mode_model_or_input(self):
        with self.assertRaises(ValueError):
            self.engine("identity")
        with self.assertRaises(ValueError):
            self.engine("face", "../../bad")
        with self.assertRaises(ValueError):
            self.engine("face", "yolo11n_pose")
        self.assertEqual(self.board.loads, [])
        e = self.engine("hand")
        for img in (Image(320, 240), Image(fmt=2)):
            with self.assertRaises(ValueError):
                e.step(img)
        self.assertEqual(self.board.calls, [])

    def test_hands_mirror_and_frame_stability(self):
        for shape in ("point", "ok", "fist", "thumb", "victory", "palm"):
            for mirror in (True, False):
                with self.subTest(shape=shape, mirror=mirror):
                    e = self.engine("hand")
                    self.board.objs = [hand(shape, mirror=mirror)]
                    self.assertEqual(self.frame(e)["score"], 0)
                    out = self.frame(e)
                    self.assertEqual((out["event"], out["score"]), (shape, 1))
                    self.assertEqual(len(out["points"]), 21)
                    for _ in range(8):
                        self.assertEqual(self.frame(e)["score"], 0)
                    e.close()
        self.assertEqual(
            self.board.calls[0],
            (
                "HandLandmarks",
                (),
                dict(conf_th=0.7, iou_th=0.45, conf_th2=0.8, landmarks_rel=False),
            ),
        )

    def test_wave_requires_reversal_and_continuity(self):
        e = self.engine("hand")
        for shift in (0, 15, 35, 70, 95):
            self.board.objs = [hand("palm", shift)]
            self.assertNotEqual(self.frame(e)["event"], "wave")
        self.board.objs = [hand("palm", 4)]
        self.assertEqual(self.frame(e)["event"], "wave")
        self.frame(e, 1.2)
        self.board.objs = [hand("palm", 85)]
        self.frame(e)
        self.board.objs = []
        self.frame(e)
        self.board.objs = [hand("palm", 0)]
        self.assertNotEqual(self.frame(e)["event"], "wave")

    def test_desktop_low_score_requires_stability_and_is_opt_in(self):
        for responsive in (False, True):
            e = self.engine("hand", responsive=responsive)
            obj = hand("victory")
            obj.score = 0.62
            self.board.objs = [obj]
            self.assertEqual(self.frame(e, 0.09)["event"], "idle")
            out = self.frame(e, 0.09)
            self.assertEqual(out["event"], "victory" if responsive else "idle")
            if responsive:
                self.assertEqual(
                    self.board.calls[-1][2],
                    dict(conf_th=0.48, iou_th=0.45, conf_th2=0.55, landmarks_rel=False),
                )
                self.assertEqual(len(out["points"]), 21)
                obj.score = 0.45
                self.assertNotIn("bbox", self.frame(e))

    def test_desktop_small_margin_and_strict_partial_results(self):
        e = self.engine("hand", responsive=True)
        self.board.objs = [hand("palm", dx=-230)]
        self.frame(e, 0.1)
        out = self.frame(e, 0.1)
        self.assertEqual(out["event"], "palm")
        self.assertEqual(out["points"][4][0], 0)
        for marker in ((-1, -1), (0, 0), (800, 145), (float("nan"), 64)):
            h = hand("palm")
            h.points[20:22] = marker
            self.board.objs = [h]
            out = self.frame(e)
            self.assertTrue(out["partial"])
            self.assertNotIn("bbox", out)
            self.assertNotIn("points", out)
            self.assertEqual((out["event"], out["score"]), ("idle", 0))
        h = hand("palm")
        h.points = h.points[:-3]
        self.board.objs = [h]
        self.assertTrue(self.frame(e)["partial"])
        for raw in ([], [0] * 71, [27] * 71):
            self.board.objs = [NS(points=raw, score=0.9)]
            out = self.frame(e)
            self.assertNotIn("partial", out)
            self.assertNotIn("bbox", out)

    def test_desktop_partial_hand_does_not_mask_second(self):
        e = self.engine("hand", responsive=True)
        clipped = hand("palm", dx=-280)
        clipped.score = 0.98
        self.board.objs = [clipped]
        self.assertTrue(self.frame(e)["partial"])
        self.board.objs.append(hand("thumb"))
        self.frame(e)
        self.assertEqual(self.frame(e)["event"], "thumb")

    def test_desktop_stationary_wrist_wave_including_tilted_hand(self):
        for initial in (0, 90):
            e = self.engine("hand", responsive=True)
            events, moving = [], []
            for degrees in (0, 10, 20, 10, 0, 0, 0):
                self.board.objs = [rocking_hand(initial + degrees)]
                out = self.frame(e, 0.1)
                moving.append(out["waving"])
                events.append(out["event"])
            self.assertTrue(moving[2])
            self.assertNotIn("wave", events[:3])
            self.assertEqual(events.count("wave"), 1)
            self.assertEqual(events[-1], "palm")

    def desktop_events(self, frames, dt=0.05):
        e = self.engine("hand", responsive=True)
        events = []
        for obj in frames:
            self.board.objs = [] if obj is None else [obj]
            events.append(self.frame(e, dt)["event"])
        e.close()
        return events

    def test_desktop_three_frame_wave_across_rates_and_angles(self):
        for dt in (0.04, 0.05, 0.06, 0.10, 0.16):
            for sign in (-1, 1):
                for angle in (-90, 0, 45, 90):
                    with self.subTest(dt=dt, angle=angle, direction=sign):
                        seq = (rocking_hand(angle + x * sign) for x in (0, 18, 0))
                        self.assertEqual(self.desktop_events(seq, dt)[-1], "wave")
                for width in (43, 80, 135):
                    for mirror in (False, True):
                        with self.subTest(dt=dt, dx=width, mirror=mirror, direction=sign):
                            seq = (hand("palm", x * sign, mirror) for x in (0, width, 0))
                            self.assertEqual(self.desktop_events(seq, dt)[-1], "wave")

    def test_desktop_wave_midstroke_entry_and_shape_flicker(self):
        palm = lambda x: hand("palm", x)
        self.assertEqual(self.desktop_events(map(palm, (0, 23, -23, 23)))[-1], "wave")
        for miss in (None, hand("fist", 43), hand("victory", 50), hand("palm", -280)):
            for seq in ((palm(0), miss, palm(75), palm(0)), (palm(0), palm(75), miss, palm(0))):
                events = self.desktop_events(seq)
                self.assertEqual(events[-1], "wave")
                self.assertEqual(events.count("wave"), 1)
        blurry = palm(72)
        blurry.points[-12:] = hand("fist", 72).points[-12:]  # little finger curls at the turn
        self.assertEqual(self.desktop_events((palm(0), blurry, palm(0))), ["idle", "idle", "wave"])

    def test_desktop_fast_negative_sequences(self):
        palm = lambda x: hand("palm", x)
        for dt in (0.04, 0.05, 0.06, 0.10, 0.16):
            for seq in (
                (0, 210, 0),
                (0, 35, 75, 100),
                (0, 90, 75, 78, 70),
                (0, 12, -12, 11, -12),
                (0, 30, 0, 30, 0),
            ):
                self.assertNotIn("wave", self.desktop_events(map(palm, seq), dt))
            for angles in ((0, 3, -3, 4, -4, 0), (0, 15, 30, 45)):
                self.assertNotIn("wave", self.desktop_events(map(rocking_hand, angles), dt))
            for gesture in ("victory", "point", "fist", "thumb", "ok"):
                seq = (hand(gesture, x) for x in (0, 75, 0, 75, 0))
                self.assertNotIn("wave", self.desktop_events(seq, dt))
        self.assertNotIn("wave", self.desktop_events(map(palm, (0, 65, 0)), 0.025))
        self.assertNotIn("wave", self.desktop_events((palm(0), palm(80), *[None] * 4, palm(0))))
        self.assertNotIn(
            "wave", self.desktop_events((palm(0), palm(80), *[hand("fist")] * 4, palm(0)))
        )

    def test_desktop_wave_bridges_one_short_gap_only(self):
        for gap, expected in ((0.1, True), (0.5, False)):
            e = self.engine("hand", responsive=True)
            for dx in (0, 80):
                self.board.objs = [hand("palm", dx)]
                self.frame(e, 0.1)
            self.board.objs = []
            self.assertEqual(self.frame(e, gap)["event"], "idle")
            self.board.objs = [hand("palm")]
            self.assertEqual(self.frame(e, 0.1)["event"] == "wave", expected)

    def test_desktop_no_wave_from_jitter_or_two_hands(self):
        for pattern in ("jitter", "alternate", "multiple", "one-way"):
            e = self.engine("hand", responsive=True)
            for i in range(10):
                dx = 12 if pattern == "jitter" else 95
                dx = i * 10 if pattern == "one-way" else dx * (i % 2)
                self.board.objs = [hand("palm", dx, mirror=pattern == "alternate" and i % 2 == 1)]
                if pattern == "multiple":
                    self.board.objs.append(hand("palm", dx=-120))
                self.assertNotEqual(self.frame(e, 0.1)["event"], "wave")

    def test_two_hands_and_swapping_sides_do_not_wave(self):
        e = self.engine("hand")
        for i in range(9):
            self.board.objs = [hand("palm", 85 if i % 2 else 0, mirror=bool(i % 2))]
            if i < 4:
                self.board.objs.append(hand("palm", dx=-120))
            self.assertNotEqual(self.frame(e)["event"], "wave")

    def test_missing_or_clipped_hand_is_rejected(self):
        e = self.engine("hand")
        clipped = hand("palm", dx=-280)
        for obj in (
            clipped,
            NS(points=[0] * 70, score=0.95),
            NS(points=[0] * 71, score=0.95),
            NS(score=0.4),
        ):
            self.board.objs = [obj]
            self.assertNotIn("points", self.frame(e))
            self.assertEqual(self.frame(e)["score"], 0)

    def test_choose_largest_visible_face_only(self):
        e = self.engine("face")
        self.board.face = mesh()
        self.board.objs = [face(115), face(310), face(204)]
        self.frame(e)
        self.assertEqual(self.frame(e)["event"], "near")
        self.assertEqual(sum(call[0] == "crop" for call in self.board.calls), 2)

    def test_load_failure_drops_first_stage(self):
        class Unavailable:
            def __init__(self, **kwargs):
                raise RuntimeError("no model")

        self.board.maix.nn.FaceLandmarks = Unavailable
        with self.assertRaisesRegex(RuntimeError, "no model"):
            self.engine("face")
        self.assertTrue(all(ref() is None for ref in self.board.live))

    def test_rest_rearms_and_score_cooldown(self):
        e = self.engine("hand")
        self.board.objs = [hand("point")]
        self.frame(e)
        self.assertEqual(self.frame(e)["score"], 1)
        self.board.objs = [hand("fist")]
        self.frame(e)
        self.assertEqual(self.frame(e)["score"], 0)
        self.board.objs = []
        self.frame(e, 0.52)
        self.board.objs = [hand("point")]
        self.frame(e, 0.55)
        self.assertEqual(self.frame(e)["score"], 1)

    def test_pose_challenge_full_loop(self):
        e = self.engine("pose")
        self.board.objs = [pose("both")]
        self.frame(e)
        self.assertEqual(self.frame(e)["score"], 0)
        for i, shape in enumerate(("raise", "both", "spread", "heart", "cross")):
            self.board.objs = [pose(shape, mirror=bool(i % 2))]
            self.frame(e, 1.2)
            out = self.frame(e)
            self.assertEqual((out["event"], out["score"]), (shape, 1))
            self.assertIn("第%d招" % (1 + ((i + 1) % 5)), out["detail"])
            self.assertEqual(out["bbox"], [110, 50, 410, 430])
        self.assertEqual(self.board.calls[0][2]["keypoint_th"], 0.5)

    def test_invisible_pose_and_low_confidence(self):
        e = self.engine("pose")
        for obj in (pose("missing"), NS(score=0.3), NS(score=0.8, x=0, y=0, w=1, h=1)):
            self.board.objs = [obj]
            self.assertNotIn("points", self.frame(e))
        bad = pose("raise")
        bad.points = [0, 0] * 17
        self.board.objs = [bad]
        self.assertEqual(self.frame(e)["score"], 0)

    def test_face_geometry_and_small_overlay(self):
        e = self.engine("face")
        for kind in ("smile", "mouth", "tilt", "near"):
            self.board.objs = [face(310 if kind == "near" else 180)]
            self.board.face = mesh(kind)
            self.frame(e, 1.2)
            out = self.frame(e)
            self.assertEqual((out["event"], out["score"]), (kind, 1))
            self.assertEqual(len(out["points"]), 16)
        self.assertIn(("FaceLandmarks", (0.5, True, False), {}), self.board.calls)

    def test_blink_requires_open_closed_open(self):
        e = self.engine("face")
        self.board.objs = [face()]
        for kind in ("closed", "neutral", "closed"):
            self.board.face = mesh(kind)
            self.assertEqual(self.frame(e)["score"], 0)
        self.board.face = mesh()
        output = self.frame(e)
        self.assertEqual((output["event"], output["score"]), ("blink", 1))
        self.assertEqual(self.frame(e)["score"], 0)

    def test_blink_lost_face_or_long_closure(self):
        e = self.engine("face")
        for kind in ("lost", "jump", "long"):
            self.board.objs = [face()]
            self.board.face = mesh()
            self.frame(e, 1.0)
            self.board.face = mesh("closed")
            self.frame(e)
            if kind == "lost":
                self.board.objs = []
                self.frame(e)
                self.board.objs = [face()]
            elif kind == "jump":
                self.board.objs = [face(dx=150)]
            self.board.face = mesh()
            self.assertEqual(self.frame(e, 0.75 if kind == "long" else 0.16)["score"], 0)

    def test_invalid_face_landmarks(self):
        e = self.engine("face")
        self.board.objs = [face()]
        for value in (
            None,
            NS(valid=False),
            NS(valid=True, points=[]),
            NS(valid=True, points=[-1] * 956),
        ):
            self.board.face = value
            self.assertNotIn("points", self.frame(e))
        self.board.no_crop = True
        self.assertNotIn("points", self.frame(e))

    def test_smile_local_grayscale_and_no_other_label(self):
        e = self.engine("smile")
        self.board.objs = [face()]
        self.assertEqual(self.board.loads[1][1]["model"], "")
        for result in ([], [(0, 0.62)], [(2, 0.98)], [(1, 0.90)]):
            self.board.happy = result
            out = self.frame(e)
            self.assertEqual(out["score"], 0)
            self.assertNotIn("sad", str(out))
        self.board.happy = [(0, 0.90)]
        self.frame(e)
        self.assertEqual(self.frame(e)["score"], 1)
        self.assertIn(("classify", 2, {"softmax": True}), self.board.calls)
        self.assertEqual(self.board.calls[1][1][-3:], (48, 48, 0.9))

    def test_no_image_reference_kept(self):
        e = self.engine("face")
        self.board.objs = [face()]
        self.board.face = mesh()
        img = Image()
        ref = weakref.ref(img)
        e.step(img)
        del img
        self.assertIsNone(ref())

    def test_probe_exercises_both_second_stages(self):
        self.board.face = NS(valid=False)
        detected = pet_face_probe.probe("face")
        self.assertTrue(detected["landmark_call"])
        self.assertFalse(detected["synthetic_valid"])
        self.board.face = mesh()
        self.assertEqual(pet_face_probe.probe("face", "yolo11s_face")["point_pairs"], 478)
        classified = pet_face_probe.probe("smile")
        self.assertTrue(classified["grayscale_call"])
        self.assertEqual(classified["crop"], [48, 48])
        self.assertTrue(all(ref() is None for ref in self.board.live))

    def test_probe_catches_unreached_or_empty_second_stage(self):
        self.board.no_crop = True
        with self.assertRaisesRegex(RuntimeError, "no aligned crop"):
            pet_face_probe.probe("face")
        self.board.no_crop = False
        self.board.happy = []
        with self.assertRaisesRegex(RuntimeError, "bad classifier"):
            pet_face_probe.probe("smile")


if __name__ == "__main__":
    unittest.main()
