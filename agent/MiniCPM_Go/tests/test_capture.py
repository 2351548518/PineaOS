import sys, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ambient_sensor as worker


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.time = 0.0
        self.cam, self.isp, self.view = Mock(), Mock(), Mock()
        self.cam.read.return_value = "copy"
        self.reader = worker.Capture(self.cam, lambda: self.time)
        self.isp.apply.return_value = True
        self.view.read.return_value = "view"
        hook = patch.object(worker, "accelerators", return_value=(self.isp, self.view))
        self.probe = hook.start()
        self.addCleanup(hook.stop)

    def test_safe_to_stop_while_warming(self):
        self.assertEqual(self.reader.read(250), "copy")
        self.assertTrue(self.reader.release())
        self.probe.assert_not_called()
        self.isp.reset.assert_not_called()

    def test_warmup_once_and_confirm_first_three_valid_buffers(self):
        self.time = 1.19
        self.assertEqual(self.reader.read(250), "copy")
        self.time = 1.21
        self.view.read.side_effect = [None, "view", "view", "view", "view"]
        self.assertIsNone(self.reader.read(250))
        for i in range(4):
            self.assertEqual(self.reader.read(250), "view")
        self.assertEqual([c.args[1] for c in self.view.read.call_args_list], [True] * 4 + [False])
        self.probe.assert_called_once_with(self.cam)
        self.isp.apply.assert_called_once_with()
        self.assertTrue(self.reader.paced)
        self.reader.release()
        self.isp.reset.assert_called_once_with()

    def test_incompatible_pool_falls_back_for_lease(self):
        self.time = 10.0
        self.view.read.side_effect = RuntimeError("geometry")
        for i in range(3):
            self.assertEqual(self.reader.read(250), "copy")
        self.view.read.assert_called_once()
        self.assertIsNone(self.reader.frames)
        self.assertTrue(self.reader.paced)
        self.isp.reset.return_value = False
        self.assertFalse(self.reader.release())

    def test_rejected_rate_does_not_change_schedule(self):
        self.time = 3.0
        self.isp.apply.return_value = False
        self.assertEqual(self.reader.read(250), "view")
        self.assertFalse(self.reader.paced)

    def test_deferred_driver_status(self):
        self.probe.side_effect = [None, (self.isp, self.view)]
        self.time = 2.0
        self.assertEqual(self.reader.read(250), "copy")
        self.time = 2.1
        self.assertEqual(self.reader.read(250), "copy")
        self.time = 2.3
        self.assertEqual(self.reader.read(250), "view")
        self.assertEqual(self.probe.call_count, 2)
        self.isp.apply.assert_called_once_with()

    def test_unavailable_acceleration(self):
        self.probe.return_value = None, None
        self.time = 2.0
        self.assertEqual(self.reader.read(250), "copy")
        self.assertFalse(self.reader.paced)
        self.assertTrue(self.reader.release())


class Guards(unittest.TestCase):
    def test_unknown_runtime(self):
        with patch.dict(sys.modules, {"maix": NS(__version__="other")}):
            self.assertEqual(worker.accelerators(Mock()), (None, None))

    def test_strict_mode_and_wrong_profile(self):
        cam = NS(get_channel=lambda: 0)
        with (
            patch.dict(sys.modules, {"maix": NS(__version__="4.12.6")}),
            patch.object(sys, "version_info", (3, 13)),
            patch.object(worker.os.path, "exists", return_value=True) as enabled,
            patch(
                "builtins.open",
                unittest.mock.mock_open(read_data=b"AX620E_ISP_V4.0.39 binFileName other"),
            ) as status,
        ):
            self.assertEqual(worker.accelerators(cam), (None, None))
            status.assert_not_called()
            enabled.return_value = False
            self.assertEqual(worker.accelerators(cam), (None, None))
            status.assert_called_once()


if __name__ == "__main__":
    unittest.main()
