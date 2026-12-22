"""Lifecycle of the retained compatibility route, using simulated hardware."""

import os
from pathlib import Path
import signal
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import retained as route


class RetainedHandoff(unittest.TestCase):
    def use(self, manager):
        self.addCleanup(manager.stop)
        return manager.start()

    def setUp(self):
        self.maix = SimpleNamespace(key=Mock(), comm=Mock(), display=Mock(), touchscreen=Mock())
        self.use(patch.dict(sys.modules, {"maix": self.maix}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.next = self.root / "next"
        self.info = self.root / "app.info"
        self.info.write_text(
            "[benchmark]\nexec=main.py\n[imu_ahrs]\nexec=main.py\n[settings]\nexec=settings\n"
        )
        (self.root / "inflight").touch()
        self.use(patch.object(route.session, "APPS", self.root))
        self.use(patch.object(route.hardware, "STATE", self.root))
        self.use(patch.object(route.hardware, "NEXT", self.next))
        self.pet = self.use(patch.object(route.hardware, "enabled", return_value=False))
        self.settings = self.use(patch.object(route.hardware, "supported", return_value=True))
        self.release = self.use(patch.object(route.hardware, "released", return_value=True))
        self.pin = self.use(patch.object(route.session, "verified", return_value=True))
        self.memory = self.use(
            patch.object(route.pacing, "snapshot", return_value={"available": 224})
        )
        self.use(patch.object(route.pacing, "coalesce_listener", return_value=False))
        self.select = self.use(patch.object(route.select, "select", return_value=([True], [], [])))
        self.start = self.use(patch.object(route.subprocess, "Popen"))
        self.proc = self.start.return_value.__enter__.return_value
        self.proc.poll.return_value = self.proc.returncode = 0
        self.proc.stdout.read.return_value = b"R"
        self.proc.stdin.write.return_value = 1
        self.host = Mock(ending=False, current=None)
        self.host.standby.paused = None
        self.host.app.need_exit.return_value = False
        self.touch = self.host.touch
        self.host.touch_wait_fd = 41
        self.host.find_touch_fd.return_value = 9
        self.events = []

    def run_app(self, name="benchmark", compat=True):
        with patch.object(os, "listdir", return_value=[]):
            return route.try_visit(self.host, self.events.append, {"id": name, "compat": compat})

    def test_does_not_rebind_uart_twice(self):
        self.host.uart_rebound = True
        self.assertFalse(self.run_app())
        self.start.assert_not_called()
        self.maix.comm.rm_default_comm_listener.assert_not_called()

    def test_declines_without_confirmation_or_pin(self):
        self.assertFalse(self.run_app(compat=False))
        for name in ("map_omni_cam2", "picoclaw", "minicpm_go", "camera", "../settings"):
            self.assertFalse(self.run_app(name))
        self.pin.return_value = self.settings.return_value = False
        for name in route.ENTRIES:
            self.assertFalse(self.run_app(name))
        self.start.assert_not_called()
        self.touch.close.assert_not_called()

    def test_cold_fallback_for_changed_registry(self):
        for record in ("", "[benchmark]\nexec=main.sh\n", "[benchmark]\nexec=main.py\n" * 2):
            self.info.write_text(record)
            self.assertFalse(self.run_app())
        self.start.assert_not_called()

    def test_busy_overlay_pending_and_memory(self):
        for file in ("stock", "disable-retained", "activity.json", "next"):
            marker = self.root / file
            marker.touch()
            self.assertFalse(self.run_app())
            marker.unlink()
        self.pet.return_value = True
        self.assertFalse(self.run_app())
        self.pet.return_value = False
        self.memory.return_value = {"available": 191}
        self.assertFalse(self.run_app())
        self.memory.return_value = {}
        self.assertFalse(self.run_app())
        self.start.assert_not_called()

    def test_preparation_has_no_permission_to_run_on_timeout_or_pin_change(self):
        self.select.return_value = ([], [], [])
        self.assertFalse(self.run_app())
        self.select.return_value = ([True], [], [])
        self.pin.side_effect = [True, False]
        self.assertFalse(self.run_app())
        self.proc.stdin.write.assert_not_called()
        self.touch.close.assert_not_called()
        self.assertFalse(self.host.ending)

    def test_release_must_finish_before_application(self):
        self.release.return_value = False
        self.assertTrue(self.run_app())
        self.proc.stdin.write.assert_not_called()
        self.maix.display.Display.assert_not_called()
        self.assertTrue(self.host.ending)

    def test_exclusive_order(self):
        def go(msg):
            self.assertEqual(msg, b"G")
            self.touch.close.assert_called_once()
            self.maix.comm.rm_default_comm_listener.assert_called_once()
            self.maix.key.rm_default_listener.assert_called_once()
            self.assertIsNone(self.host.screen)
            self.assertIsNone(self.host.touch)
            self.assertIsNone(self.host.touch_wait_fd)
            self.assertTrue(self.host.ending)
            return 1

        self.proc.stdin.write.side_effect = go
        self.assertTrue(self.run_app())
        self.assertEqual(
            self.start.call_args.args[0][-3:],
            [route.PYTHON, "-B", str(self.root / "benchmark" / "main.py")],
        )
        self.assertTrue(self.start.call_args.kwargs["start_new_session"])
        self.assertTrue(self.start.call_args.kwargs["close_fds"])
        self.proc.stdin.write.assert_called_once()
        self.assertEqual(self.release.call_count, 2)
        self.assertEqual(
            self.events, ["leaving benchmark", "exclusive benchmark", "returning benchmark"]
        )
        self.maix.display.Display.assert_called_once_with(width=640, height=480)
        self.maix.comm.add_default_comm_listener.assert_called_once()
        self.host.home.assert_called_once()
        self.assertEqual(self.host.touch_wait_fd, 9)
        self.assertFalse(self.host.ending)
        self.assertTrue(self.host.wait_lift)

    def test_settings_uses_binary(self):
        self.assertTrue(self.run_app("settings"))
        self.assertEqual(self.start.call_args.args[0][-1], str(self.root / "settings" / "settings"))
        self.pin.assert_not_called()
        self.assertEqual(self.settings.call_count, 2)

    def test_clean_sigint_and_free_vo_resume(self):
        self.proc.returncode = -signal.SIGINT
        self.assertTrue(self.run_app("imu_ahrs"))
        self.host.home.assert_called_once()

    def test_shutdown_propagates_without_resume(self):
        self.host.app.need_exit.side_effect = [False, True]
        self.proc.poll.return_value = None
        self.assertTrue(self.run_app())
        self.proc.send_signal.assert_called_once_with(signal.SIGINT)
        self.maix.display.Display.assert_not_called()

    def test_pollable_exit_on_supported_linux(self):
        self.proc.poll.side_effect = [None, 0]
        with (
            patch.object(os, "pidfd_open", return_value=17, create=True),
            patch.object(os, "close") as close_fd,
        ):
            self.assertTrue(route._finished(self.proc, self.host.app))
            self.select.assert_called_once_with([17], [], [], 0.25)
            close_fd.assert_called_once_with(17)

    def test_kernel_without_pidfds(self):
        self.proc.poll.side_effect = [None, 0]
        with (
            patch.object(os, "pidfd_open", side_effect=OSError, create=True),
            patch.object(route.time, "sleep") as sleep,
        ):
            self.assertTrue(route._finished(self.proc, self.host.app))
            sleep.assert_called_once_with(0.025)

    def test_ticket_forwards_to_manager_without_replay(self):
        def leaving():
            self.next.touch()
            return 0

        self.proc.poll.side_effect = leaving
        self.assertTrue(self.run_app())
        self.assertTrue(self.next.is_file())
        self.start.assert_called_once()
        self.maix.display.Display.assert_not_called()

    def test_failed_exit_does_not_resume(self):
        self.proc.returncode = 1
        self.assertTrue(self.run_app())
        self.start.assert_called_once()
        self.maix.display.Display.assert_not_called()

    def test_busy_vo_does_not_resume(self):
        self.release.side_effect = [True, False]
        self.assertTrue(self.run_app())
        self.start.assert_called_once()
        self.maix.display.Display.assert_not_called()

    def test_broken_pipe_does_not_replay(self):
        self.proc.stdin.write.side_effect = BrokenPipeError
        self.assertTrue(self.run_app())
        self.start.assert_called_once()
        self.maix.display.Display.assert_not_called()

    def test_long_press_uses_installed_sdk_without_compat_handoff(self):
        import main

        host = main.Host.__new__(main.Host)
        host.index = {"benchmark": {"id": "benchmark", "name": "跑分", "managed": True}}
        host.hosted = Mock()
        host.handoff = Mock()
        with (
            patch.object(route.session, "sdk_ready", return_value=True),
            patch.object(main, "verified", return_value=True),
        ):
            host.choose("benchmark", exclusive=True)
        host.hosted.assert_called_once_with(host.index["benchmark"])
        host.handoff.assert_not_called()

    def test_long_press_dispatches_once_without_confirmation_in_real_host(self):
        import main

        host = main.Host.__new__(main.Host)
        host.ui = Mock()
        host.paint = Mock()
        host.standby = Mock(spare=None, paused=None)
        host.screen = Mock()
        host.app = Mock()
        host.ending = False
        host.error = False
        host.index = {"benchmark": {"id": "benchmark", "name": "跑分", "managed": True}}
        # This fixture represents a restored legacy app, regardless of
        # whether the machine running the test has the current Rust app.
        with (
            patch.object(route.session, "sdk_ready", return_value=False),
            patch.object(main, "read_ahead"),
            patch.object(main, "NEXT", self.next),
            patch.object(main, "list_apps", return_value=list(host.index.values())),
            patch.object(main, "update_status") as update,
            patch.object(route, "try_visit", return_value=True) as visit,
        ):
            host.choose("benchmark", exclusive=True)
            update.assert_not_called()
            host.ui.transition.assert_called_once()
            self.assertEqual(host.ui.transition.call_args.args[1], "loading")
            visit.assert_called_once()
            self.assertTrue(visit.call_args.args[2]["compat"])
            host.app.switch_app.assert_not_called()


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux parent-death signal")
class GuardedChild(unittest.TestCase):
    def test_gate_before_exec(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(route, "PYTHON", sys.executable),
            patch.object(route.session, "APPS", Path(directory)),
        ):
            target = Path(directory) / "benchmark"
            target.mkdir()
            invoked = target / "ran"
            (target / "main.py").write_text("open('ran','x').close()")
            for grant in (False, True):
                with route._prepare("benchmark") as child:
                    self.assertTrue(route.select.select([child.stdout], [], [], 5)[0])
                    self.assertEqual(child.stdout.read(1), b"R")
                    self.assertFalse(invoked.exists())
                    if grant:
                        self.assertEqual(child.stdin.write(b"G"), 1)
                    child.stdin.close()
                    self.assertEqual(child.wait(timeout=5), 0 if grant else 126)
                self.assertEqual(invoked.exists(), grant)


if __name__ == "__main__":
    unittest.main()
