"""Mocked detector/tracker state and original MaixCAM2 settings."""

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK/app"))
spec = importlib.util.spec_from_file_location("tracker_driver", ROOT / "app/object_adapter.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock()
        self.model.input_width.return_value = 320
        self.model.input_height.return_value = 320
        self.model.input_format.return_value = 1
        self.cam = Mock()
        self.img = self.cam.read.return_value
        self.img.width.return_value = self.img.height.return_value = 320
        self.track = Mock()
        self.maix = NS(
            nn=NS(YOLO11=Mock(return_value=self.model)),
            camera=NS(Camera=Mock(return_value=self.cam)),
            image=NS(),
            tracker=NS(
                ByteTracker=Mock(return_value=self.track), Object=Mock(side_effect=lambda *a: a)
            ),
        )
        self.modules = patch.dict(sys.modules, {"maix": self.maix})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.a = driver.ObjectAdapter()
        self.addCleanup(self.a.close)

    def test_people_only_keep_all_history_and_total(self):
        self.assertEqual(self.a.request("model", "tracker yolo11s"), ("vision", "ready"))
        self.maix.nn.YOLO11.assert_called_once_with(
            model="/root/models/yolo11s.mud", dual_buff=True
        )
        self.maix.tracker.ByteTracker.assert_called_once_with(120, 0.4, 0.6, 0.8, 10)
        first = NS(x=40, y=150, w=10, h=20, class_id=0, score=0.9)
        last = NS(x=48, y=203, w=10, h=20)
        self.model.detect.return_value = [first, NS(class_id=2)]
        self.track.update.return_value = [
            NS(lost=True),
            NS(id=14, score=0.88, lost=False, history=[first, last]),
        ]
        kind, frame = self.a.read()
        self.assertEqual(kind, "frame")
        self.assertEqual(frame.splitlines()[1:], ["2", "14 880 48 203 10 20 45 160"])
        self.model.detect.assert_called_once_with(self.img, conf_th=0.3, iou_th=0.45)
        self.track.update.assert_called_once_with([(40, 150, 10, 20, 0, 0.9)])

    def test_empty_frames_age_tracks_and_pause_stops_reads(self):
        self.a.request("model", "tracker yolo11s")
        self.model.detect.return_value = []
        self.track.update.return_value = []
        self.assertEqual(self.a.read()[1].splitlines()[1], "0")
        self.track.update.assert_called_once_with([])
        self.a.request("freeze", "1")
        self.assertIsNone(self.a.read())
        self.a.request("freeze", "0")
        self.a.read()
        self.assertEqual(self.cam.read.call_count, 2)
        self.a.close()
        self.a.close()
        self.cam.close.assert_called_once()

    def test_invalid_model_and_failed_tracker(self):
        self.assertEqual(self.a.request("model", "anything"), ("vision", "error"))
        self.maix.nn.YOLO11.assert_not_called()
        self.maix.tracker.ByteTracker.side_effect = RuntimeError()
        self.assertEqual(self.a.request("model", "tracker yolo11s"), ("vision", "error"))
        self.cam.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
