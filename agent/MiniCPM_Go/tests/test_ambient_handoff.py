"""Cooperative handoff without opening a real microphone or camera."""

import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import live


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock = Path(tmp.name) / "busy"
        self.marker = self.lock.with_name(".buddy-media")
        patcher = patch.multiple(live, BUSY=self.lock, DESK_MEDIA=self.marker)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lock.write_text(str(os.getppid()))
        st = self.lock.stat()
        self.marker.write_text(json.dumps([st.st_dev, st.st_ino, str(os.getppid())]))

    def test_wait_for_desktop(self):
        with patch.object(live.time, "sleep", side_effect=lambda *_: self.lock.unlink()) as delay:
            with live.resources():
                self.assertEqual(self.lock.read_text(), str(os.getpid()))
        delay.assert_called_once()
        self.assertFalse(self.lock.exists())

    def test_do_not_steal_existing_lock(self):
        for invalid in ('{}', 'not json', '[]', '[1,2,"3"]'):
            self.marker.write_text(invalid)
            with patch.object(live.time, "sleep") as delay:
                with self.assertRaises(ValueError), live.resources():
                    pass
                delay.assert_not_called()
            self.assertEqual(self.lock.read_text(), str(os.getppid()))

    def test_hung_camera_fails_closed(self):
        with patch.object(live.time, "monotonic", side_effect=[5, 5.1, 6.6]):
            with self.assertRaises(ValueError), live.resources():
                pass
        self.assertEqual(self.lock.read_text(), str(os.getppid()))
