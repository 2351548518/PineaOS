"""Synthetic MobileNet SDK and a temporary private storage directory only."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / "frameworks/PineaSDK/app"))
spec = importlib.util.spec_from_file_location("classifier_driver", ROOT / "app/learning_adapter.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class Model:
    def __init__(self, model):
        assert model == "/root/models/mobilenet_v2_no_top.mud"
        self.n = self.samples = 0
        self.epochs = 1
        self.classify = Mock(return_value=[(0, 0.931)])

    def load(self, source):
        labels, self.samples = json.loads(Path(source).read_text())
        self.n = len(labels)
        return labels

    def input_width(self):
        return 224

    def input_height(self):
        return 224

    def class_num(self):
        return self.n

    def sample_num(self):
        return self.samples

    def add_class(self, crop):
        self.n += 1

    def add_sample(self, crop):
        self.samples += 1

    def learn(self):
        return self.epochs

    def clear(self):
        self.n = self.samples = 0

    def save(self, path, labels):
        Path(path).write_text(json.dumps([labels, self.samples]))


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name) / "private"
        self.legacy = Path(tmp.name) / "official.bin"
        self.current = self.store / "classes.bin"
        self.cam = Mock()
        self.img = self.cam.read.return_value
        self.img.width.return_value = 640
        self.img.height.return_value = 480
        self.maix = NS(
            camera=NS(Camera=Mock(return_value=self.cam)),
            image=NS(Fit=NS(FIT_COVER=7)),
            nn=NS(SelfLearnClassifier=Model),
        )
        patch.dict(sys.modules, {"maix": self.maix}).start()
        patch.object(driver, "_STORE", self.store).start()
        patch.object(driver, "_LEGACY", self.legacy).start()
        self.addCleanup(patch.stopall)
        self.a = driver.LearningAdapter()
        self.addCleanup(self.a.close)

    def start(self):
        self.assertEqual(self.a.request("model", "mobilenet_v2_no_top"), ("vision", "ready"))
        self.maix.camera.Camera.assert_called_with(640, 480)
        return self.a.read()[1].splitlines()

    def apply_action(self, op):
        self.assertEqual(self.a.request("learn_prepare", op), ("learning", "prepared"))
        self.assertIsNone(self.a.read())
        return self.a.request("learn_commit", op)

    def test_no_write_without_corresponding_confirmation(self):
        self.assertEqual(self.start()[1], "0 0 0 blank 0 -")
        for op in ("class", "sample", "train", "clear", "undo"):
            self.assertEqual(self.a.request("learn_commit", op), ("learning", "denied"))
        for op in ("sample", "train", "clear"):
            self.assertEqual(self.a.request("learn_prepare", op), ("learning", "empty"))
        self.a.request("learn_prepare", "class")
        self.assertEqual(self.a.request("learn_commit", "sample"), ("learning", "denied"))
        self.a.request("learn_cancel", "")
        self.assertFalse(self.store.exists())
        self.assertFalse(self.legacy.exists())

    def test_legacy_is_read_only_and_every_save_publishes_private_copy(self):
        original = b'[["Apple"], 2]'
        self.legacy.write_bytes(original)
        self.assertEqual(self.start()[1:], ["1 2 0 legacy 0 0.931", "Apple"])
        self.assertFalse(self.store.exists())
        self.img.resize.assert_called_once_with(224, 224, 7)
        for op in ("class", "sample", "train"):
            self.assertEqual(self.apply_action(op), ("learning", op))
            self.assertEqual(self.legacy.read_bytes(), original)
        self.assertEqual(self.a.read()[1].splitlines()[1], "2 3 1 private 0 0.931")
        self.assertEqual(json.loads(self.current.read_text()), [["Apple", "Class 2"], 3])
        self.assertEqual(self.start()[1], "2 3 0 private 0 0.931")
        self.assertEqual(list(self.store.iterdir()), [self.current])

    def test_clear_and_undo_survive_restart_without_reimport(self):
        original = b'[["Glass"], 5]'
        self.legacy.write_bytes(original)
        self.start()
        self.assertEqual(self.apply_action("clear"), ("learning", "cleared"))
        self.assertEqual(self.start()[1], "0 0 0 blank 1 -")
        self.assertEqual(self.apply_action("undo"), ("learning", "restored"))
        self.assertEqual(self.start()[1], "1 5 0 private 0 0.931")
        self.assertEqual(self.legacy.read_bytes(), original)
        self.assertEqual(self.current.read_bytes(), original)

    def test_failed_atomic_replace_restores_live_model_and_keeps_disk_state(self):
        self.start()
        self.apply_action("class")
        original = self.current.read_bytes()
        with patch.object(driver.os, "replace", side_effect=OSError("simulated I/O failure")):
            self.assertEqual(self.apply_action("sample"), ("learning", "failed"))
        self.assertEqual(self.current.read_bytes(), original)
        self.assertEqual(self.a.read()[1].splitlines()[1], "1 0 0 private 0 0.931")
        self.assertEqual(list(self.store.iterdir()), [self.current])

    def test_partial_output_is_never_published_when_sdk_raises(self):
        self.start()

        def partial(path, labels):
            Path(path).write_bytes(b"incomplete")
            raise OSError("interrupted SDK write")

        self.a._detector.save = partial
        self.assertEqual(self.apply_action("class"), ("learning", "failed"))
        self.assertFalse(self.current.exists())
        self.assertEqual(self.a._detector.class_num(), 0)
        self.assertEqual(list(self.store.iterdir()), [])

    def test_returned_save_failure_does_not_publish_partial_file(self):
        self.start()

        def partial(path, labels):
            Path(path).write_bytes(b"incomplete")
            return False

        self.a._detector.save = partial
        self.assertEqual(self.apply_action("class"), ("learning", "failed"))
        self.assertFalse(self.current.exists())
        self.assertEqual(self.a._detector.class_num(), 0)

    def test_frozen_capture_cancel_and_noop_train(self):
        self.start()
        self.apply_action("class")
        self.a.request("freeze", "1")
        self.a.request("learn_prepare", "sample")
        self.a.request("learn_cancel", "")
        self.assertIsNone(self.a.read())
        self.a.request("freeze", "0")
        self.a._detector.epochs = 0
        before = self.current.read_bytes()
        self.assertEqual(self.apply_action("train"), ("learning", "unchanged"))
        self.assertEqual(before, self.current.read_bytes())
        self.a.close()
        self.a.close()
        self.cam.close.assert_called_once()

    def test_no_clear_when_backup_cannot_be_prepared(self):
        self.start()
        self.apply_action("class")
        before = self.current.read_bytes()
        with patch.object(driver.shutil, "copyfile", side_effect=OSError("storage full")):
            self.assertEqual(self.apply_action("clear"), ("learning", "failed"))
        self.assertEqual(before, self.current.read_bytes())
        self.assertEqual(self.a._detector.class_num(), 1)


if __name__ == "__main__":
    unittest.main()
