"""Paired unit + executable deployment with no production I/O."""

from contextlib import nullcontext
import importlib.util, sys, types, unittest
from pathlib import Path
from unittest.mock import patch, Mock, call

script = Path(__file__).resolve().parents[1] / "tools" / "release_service_limits.py"
spec = importlib.util.spec_from_file_location("_service_release26_test", script)
r = importlib.util.module_from_spec(spec)
with (
    patch.dict(sys.modules, {"pwd": types.ModuleType("pwd"), "fcntl": types.ModuleType("fcntl")}),
    patch.object(sys, "path", sys.path[:]),
):
    spec.loader.exec_module(r)


class Transaction(unittest.TestCase):
    old = (b"old", b"old unit")
    new = (b"new", b"new unit")

    def setUp(self):
        live = r.v.LIVE
        unit = r.UNIT_PATH
        self.fs = {live: self.old[0], unit: self.old[1]}
        self.written = []
        self.idle = Mock(return_value="75 home")
        self.system = Mock()
        self.restart = Mock()

        def atomic(path, data, mode, guard=None):
            if guard:
                guard()
            self.written.append((path, mode))
            self.fs[path] = data

        self.read = lambda binary, config: (self.fs[binary], self.fs[config])
        for ctx in [
            patch.multiple(
                r.v,
                idle=self.idle,
                system=self.system,
                healthy=Mock(return_value=50),
                atomic=atomic,
            ),
            patch.multiple(
                r, activate=self.restart, test_running=Mock(return_value=50), read=self.read
            ),
            patch.dict(
                sys.modules, {"verify_buddy": types.SimpleNamespace(maintenance=nullcontext)}
            ),
        ]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_commit_and_restore(self):
        r.transition(self.old, self.new)
        self.assertEqual(self.written, [(r.UNIT_PATH, 0o644), (r.v.LIVE, 0o755)])
        self.assertEqual(self.read(r.v.LIVE, r.UNIT_PATH), self.new)
        r.transition(self.new, self.old)
        self.assertEqual(self.read(r.v.LIVE, r.UNIT_PATH), self.old)
        self.assertEqual(self.restart.call_args_list, [call(self.new), call(self.old)])

    def test_cancel_before_commit(self):
        self.idle.side_effect = ["75 home", "75 app"]
        with self.assertRaises(AssertionError):
            r.transition(self.old, self.new)
        self.assertFalse(self.written)
        self.restart.assert_not_called()

    def test_new_job_during_staging_preserves_running_service(self):
        self.idle.side_effect = ["75 home", "75 home", RuntimeError("task")]
        with self.assertRaises(RuntimeError):
            r.transition(self.old, self.new)
        self.assertEqual(self.read(r.v.LIVE, r.UNIT_PATH), self.old)
        self.assertFalse(any(path == r.v.LIVE for path, _ in self.written))
        self.system.assert_called_once_with("daemon-reload")
        self.restart.assert_not_called()

    def test_failed_probe_recovers_both_files(self):
        self.restart.side_effect = [OSError("unhealthy"), None]
        with self.assertRaises(OSError):
            r.transition(self.old, self.new)
        self.assertEqual(self.read(r.v.LIVE, r.UNIT_PATH), self.old)
        self.assertEqual(self.restart.call_args_list, [call(self.new), call(self.old)])

    def test_external_edit_preserved(self):
        def other(pair):
            self.fs[r.UNIT_PATH] = b"external unit"
            raise RuntimeError("changed")

        self.restart.side_effect = other
        with self.assertRaises(RuntimeError):
            r.transition(self.old, self.new)
        self.assertEqual(self.fs[r.UNIT_PATH], b"external unit")
        self.restart.assert_called_once()

    def test_backup_name_checked_first(self):
        for name in (
            "../service26-00000000",
            "service25-00000000",
            "service26-00000000/",
            "service26-0",
        ):
            with self.assertRaises(AssertionError):
                r.backup(name)


if __name__ == "__main__":
    unittest.main()
