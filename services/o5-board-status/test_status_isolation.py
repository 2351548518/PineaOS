"""Offline checks of the dedicated status unit and the recovery transaction."""

import configparser
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import release_status as release


class Unit(unittest.TestCase):
    def setUp(self):
        self.unit = (release.source(release.UNIT)).read_text(encoding="utf8")
        parsed = configparser.ConfigParser(strict=False, interpolation=None)
        parsed.read_string(self.unit)
        self.service = parsed["Service"]

    def test_account_and_paths(self):
        s = self.service
        self.assertTrue(s.getboolean("DynamicUser"))
        self.assertEqual(s["User"], "pinea-status")
        self.assertEqual(s["Group"], s["User"])
        self.assertEqual(s["ProtectSystem"], "strict")
        self.assertEqual(s["CapabilityBoundingSet"], "")
        self.assertFalse(s.getboolean("PrivateNetwork", fallback=False))
        for k in ("PrivateDevices", "ProtectHome", "NoNewPrivileges", "MemoryDenyWriteExecute"):
            self.assertTrue(s.getboolean(k))
        self.assertNotIn("ReadWritePaths", s)
        self.assertEqual(s["RestrictAddressFamilies"], "AF_INET")
        self.assertEqual(
            s["ExecStart"].split()[-1], str(release.APP / "board_status.py").replace("\\", "/")
        )

    def test_kernel_limits_and_allowed_calls(self):
        s = self.service
        self.assertEqual(s["LimitAS"], "96M")
        self.assertEqual(s["LimitNPROC"], "1")
        self.assertEqual(s["LimitNOFILE"], "32")
        self.assertEqual(s["LimitCORE"], "0")
        self.assertEqual(s["LimitFSIZE"], "0")
        self.assertNotIn("TasksMax", s)
        self.assertNotIn("MemoryMax", s)
        filters = [
            line.partition("=")[2]
            for line in self.unit.splitlines()
            if line.startswith("SystemCallFilter=")
        ]
        self.assertEqual(filters[0], "@system-service")
        self.assertEqual(len(filters), 2)
        self.assertTrue(filters[1].startswith("~"))
        self.assertTrue({"connect", "clone", "clone3", "fork", "vfork"} <= set(filters[1].split()))

    def test_candidate_digests(self):
        for key, dest in release.FILES.items():
            data = (release.source(dest.name)).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), release.NEW[key])


class Release(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.paths = {key: Path(root.name) / key for key in ("app", "unit", "copy")}
        self.old = {k: ("old-" + k).encode() for k in self.paths}
        self.new = {k: ("new-" + k).encode() for k in self.paths}
        for k, p in self.paths.items():
            p.write_bytes(self.old[k])
        self.calls = []
        for name, fake in (
            ("secure", lambda p: p.stat()),
            ("write", lambda p, data, mode: p.write_bytes(data)),
        ):
            scope = patch.object(release, name, fake)
            scope.start()
            self.addCleanup(scope.stop)

    def apply(self, restart):
        with patch.object(release, "restart", restart):
            release.swap(self.paths, self.old, self.new, True)

    def read(self):
        return {key: path.read_bytes() for key, path in self.paths.items()}

    def test_health_failure_rolls_back_and_checks_old(self):
        def restart(isolated):
            self.calls.append(isolated)
            if isolated:
                raise RuntimeError("candidate refused")

        with self.assertRaisesRegex(RuntimeError, "candidate refused"):
            self.apply(restart)
        self.assertEqual(self.calls, [True, False])
        self.assertEqual(self.read(), self.old)

    def test_only_changed_files_are_reverted(self):
        self.paths["unit"].write_bytes(b"other")
        with self.assertRaises(AssertionError):
            self.apply(self.calls.append)
        self.assertEqual(self.read(), dict(self.old, unit=b"other"))

    def test_isolated_upgrade_fallback_keeps_isolation(self):
        def restart(isolated):
            self.calls.append(isolated)
            if len(self.calls) == 1:
                raise RuntimeError("candidate refused")

        with patch.object(release, "restart", restart):
            with self.assertRaisesRegex(RuntimeError, "candidate refused"):
                release.swap(self.paths, self.old, self.new, True, previous_isolated=True)
        self.assertEqual(self.calls, [True, True])
        self.assertEqual(self.read(), self.old)

    def test_previous_set_requires_matching_service_and_daemon(self):
        def hashes(pair):
            return {k: hashlib.sha256(pair[k]).hexdigest() for k in ("unit", "app")}

        self.paths["copy"].write_bytes(self.old["unit"])
        with (
            patch.object(release, "OLD", hashes(self.old)),
            patch.object(release, "PREVIOUS", hashes(self.new)),
        ):
            self.assertIs(release.previous_set(self.paths)[1], release.OLD)
            self.paths["app"].write_bytes(self.new["app"])
            with self.assertRaises(AssertionError):
                release.previous_set(self.paths)
            self.paths["unit"].write_bytes(self.new["unit"])
            with self.assertRaises(AssertionError):
                release.previous_set(self.paths)
            self.paths["copy"].write_bytes(self.new["unit"])
            self.assertIs(release.previous_set(self.paths)[1], release.PREVIOUS)

    def test_install_and_restore(self):
        self.apply(self.calls.append)
        self.assertEqual(self.read(), self.new)
        with patch.object(release, "restart", self.calls.append):
            release.swap(self.paths, self.new, self.old, False)
        self.assertEqual(self.read(), self.old)
        self.assertEqual(self.calls, [True, False])


if __name__ == "__main__":
    unittest.main()
