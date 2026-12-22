"""Exercise the release transaction using in-memory binaries and fake health probes."""

from pathlib import Path
import importlib.util
import sys
import types
import unittest
from unittest.mock import Mock, call, patch

script = Path(__file__).resolve().parents[1] / "tools" / "release_service_isolation.py"
spec = importlib.util.spec_from_file_location("_test_service_release25", script)
release = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"pwd": types.ModuleType("pwd")}):
    spec.loader.exec_module(release)


class Transaction(unittest.TestCase):
    def setUp(self):
        self.before = b"valid-current"
        self.after = b"tested-candidate"
        self.live = self.before
        self.writes = []
        self.pid = 102
        self.state = "102 home"

        def install(target, data, mode, guard=None):
            if guard:
                guard()
            self.writes.append((data, mode))
            self.live = data

        live = Mock()
        live.stat.return_value.st_mode = 0o100755
        self.idle = Mock(side_effect=lambda: self.state)
        self.healthy = Mock(side_effect=lambda digest: self.pid)
        self.restart = Mock(return_value=202)
        stubs = patch.multiple(
            release,
            LIVE=live,
            atomic=install,
            executable=lambda path: self.live,
            idle=self.idle,
            healthy=self.healthy,
            restart=self.restart,
        )
        stubs.start()
        self.addCleanup(stubs.stop)

    def test_install_one_binary_and_restart_once(self):
        with patch("builtins.print"):
            release.swap(self.before, self.after)
        self.assertEqual(self.writes, [(self.after, 0o755)])
        self.restart.assert_called_once_with(release.sha(self.after))

    def test_busy_during_staging_prevents_swap(self):
        self.idle.side_effect = [self.state, AssertionError("new queued job")]
        with self.assertRaises(AssertionError):
            release.swap(self.before, self.after)
        self.assertEqual(self.writes, [])
        self.restart.assert_not_called()

    def test_changing_process_prevents_swap(self):
        self.healthy.side_effect = [self.pid, self.pid + 1]
        with self.assertRaises(AssertionError):
            release.swap(self.before, self.after)
        self.assertEqual(self.writes, [])
        self.restart.assert_not_called()

    def test_failed_restart_restores_and_rechecks_old_version(self):
        self.restart.side_effect = [OSError("unhealthy candidate"), 201]
        with self.assertRaises(OSError):
            release.swap(self.before, self.after)
        self.assertEqual(self.writes, [(self.after, 0o755), (self.before, 0o755)])
        self.assertEqual(self.live, self.before)
        self.assertEqual(
            self.restart.call_args_list,
            [call(release.sha(self.after)), call(release.sha(self.before))],
        )

    def test_external_change_is_not_overwritten(self):
        def concurrent_update(digest):
            self.live = b"new third-party version"
            raise OSError("unexpected switch")

        self.restart.side_effect = concurrent_update
        with self.assertRaises(OSError):
            release.swap(self.before, self.after)
        self.assertEqual(self.writes, [(self.after, 0o755)])
        self.assertEqual(self.live, b"new third-party version")

    def test_reject_untrusted_snapshot_name_before_io(self):
        with patch.object(release, "secure") as secure:
            for name in (
                "../other",
                "/tmp/x",
                "service25-a/b",
                "sensor23-abcdefgh",
                "service25-abc",
            ):
                with self.assertRaises(AssertionError):
                    release.snapshot(name)
            secure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
