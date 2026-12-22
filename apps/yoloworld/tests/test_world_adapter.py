"""Synthetic camera, ASR and feature events. No hardware or real subprocesses."""

import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE.parents[1] / "frameworks/PineaSDK/app"))
spec = importlib.util.spec_from_file_location("world_driver", BASE / "app/object_adapter.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class MicTest(unittest.TestCase):
    def test_recorder_failure_rolls_back_mic(self):
        audio = NS(Recorder=Mock(side_effect=OSError))
        with (
            patch.object(driver.device, "acquire") as grant,
            patch.object(driver.device, "release") as release,
        ):
            self.assertRaises(OSError, driver._record, 0, audio)
            grant.assert_called_once_with("microphone")
            release.assert_called_once_with(grant.return_value)


class WorldTests(unittest.TestCase):
    def setUp(self):
        self.proc = Mock()
        self.proc.poll.return_value = None
        self.spawn = patch.object(driver.subprocess, "Popen", return_value=self.proc).start()
        self.is_file = patch.object(Path, "is_file", return_value=True).start()
        self.cam = Mock()
        self.img = self.cam.read.return_value
        self.img.width.return_value = self.img.height.return_value = 320
        self.model = Mock(labels=("person",))
        self.model.input_width.return_value = self.model.input_height.return_value = 320
        self.model.input_format.return_value = 1
        self.model.detect.return_value = [NS(x=10, y=20, w=13, h=15, class_id=0, score=0.98)]
        self.maix = NS(
            camera=NS(Camera=Mock(return_value=self.cam)),
            image=NS(),
            nn=NS(YOLOWorld=Mock(return_value=self.model)),
            sys=NS(memory_info=lambda: {"hw_total": 4 * 1024**3}),
        )
        patch.dict(sys.modules, {"maix": self.maix}).start()
        self.addCleanup(patch.stopall)
        self.a = driver.ObjectAdapter()
        self.addCleanup(self.a.close)

    def test_default_path_does_not_launch_or_write(self):
        with patch.object(Path, "mkdir") as mkdir, patch.object(Path, "write_text") as write:
            self.assertEqual(self.a.request("model", "world person"), ("vision", "ready"))
            self.maix.nn.YOLOWorld.assert_called_once_with(
                str(Path("/root/models/yolo-world_1_class.mud")),
                str(Path("/root/models/yolo-world_1_class_person.bin")),
                str(Path("/root/models/yolo-world_1_class_person.txt")),
                dual_buff=True,
            )
            kind, text = self.a.read()
            self.assertEqual(kind, "frame")
            self.assertEqual(text.splitlines()[1], "10 20 13 15 980 0 0||person")
            self.model.detect.assert_called_once_with(self.img, conf_th=0.5, iou_th=0.45)
            self.a.request("freeze", "1")
            self.assertIsNone(self.a.read())
            self.a.request("freeze", "0")
            self.a.read()
            self.a.close()
            self.cam.close.assert_called_once()
            self.spawn.assert_not_called()
            mkdir.assert_not_called()
            write.assert_not_called()

    def test_missing_template_still_allows_preview(self):
        self.is_file.return_value = False
        self.assertEqual(self.a.request("model", "world person"), ("vision", "preview"))
        self.maix.nn.YOLOWorld.assert_not_called()
        self.assertEqual(len(self.a.read()[1].splitlines()), 1)

    def test_invalid_or_unsolicited_labels_do_not_launch(self):
        self.assertEqual(driver._english(" Water bottle. "), "water bottle")
        for s in ("", "桌子", "foo;who", "../dog", "a" * 100, "dog\n--path", None):
            self.assertEqual(driver._english(s), "")
        self.a.request("world_learn", "cat")
        self.a.request("freeze", "1")
        self.assertEqual(self.a.request("world_learn", "cat"), ("world_error", "label"))
        self.a.request("world_listen", "30")
        self.spawn.assert_not_called()

    def test_voice_confirmation_is_independent_of_recording(self):
        self.a.request("freeze", "1")
        with patch.object(driver.os, "set_blocking"):
            self.assertEqual(self.a.request("world_listen", "3"), ("world_stage", "loading"))
        with patch.object(
            driver.os, "read", side_effect=[b"record\ntranscribe\nlabel car\n", b"", b""]
        ):
            self.proc.poll.return_value = 0
            self.assertEqual(self.a.read(), ("world_stage", "record"))
            self.assertEqual(self.a.read(), ("world_stage", "transcribe"))
            self.assertEqual(self.a.read(), ("world_label", "car"))
        self.assertEqual(self.a.request("world_learn", "cat"), ("world_error", "label"))
        self.assertEqual(self.spawn.call_count, 1)
        self.a.request("world_cancel", "")
        self.assertEqual(self.a._label, "")

    def test_cancel_mid_recording_terminates_only_owned_child(self):
        self.a.request("freeze", "1")
        with patch.object(driver.os, "set_blocking"):
            self.a.request("world_listen", "3")
        self.a.request("world_cancel", "")
        self.proc.terminate.assert_called_once()
        self.assertIsNone(self.a._job)
        self.assertIsNone(self.a._fd)

    def test_confirmed_feature_success_and_failure_do_not_clobber_targets(self):
        self.a.request("model", "world person")
        with TemporaryDirectory() as tmp, patch.object(driver, "_ROOT", Path(tmp)):
            self.a.request("freeze", "1")
            self.a._label = "water bottle"
            self.assertEqual(
                self.a.request("world_learn", "water bottle"), ("world_stage", "learning")
            )
            args, kw = self.spawn.call_args
            self.assertNotIn("water bottle", args[0])
            self.assertFalse(kw.get("shell", False))
            self.assertEqual(kw["env"]["HF_HUB_OFFLINE"], "1")
            feature, labels, _ = self.a._pending
            self.assertEqual(labels.read_text(), "water bottle\n")
            feature.write_bytes(b"mock")
            self.proc.poll.return_value = 0
            self.assertEqual(self.a.read(), ("world_active", "water bottle"))
            self.assertEqual(self.a._current[2], "water bottle")
            self.a.request("freeze", "1")
            self.a._label = "chair"
            self.a.request("world_learn", "chair")
            failed_dir = self.a._pending[0].parent
            self.proc.poll.return_value = 1
            self.assertEqual(self.a.read(), ("world_error", "learn"))
            self.assertFalse(failed_dir.exists())
            self.assertEqual(self.a._current[2], "water bottle")
            self.assertTrue(feature.exists())


if __name__ == "__main__":
    unittest.main()
