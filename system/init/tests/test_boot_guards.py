"""Boot guards using fake files and mocked system calls only."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import boot_checks
import boot_repairs


class BootGuards(unittest.TestCase):
    def test_unpinned_script_does_not_execute(self):
        with patch.object(boot_checks.subprocess, "run") as run:
            with self.assertRaises(AssertionError):
                boot_checks.candidate(b"unexpected" + boot_checks.END)
            run.assert_not_called()

    def test_modified_dropin_prevents_any_partial_undo(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(boot_repairs, "SYSTEM", Path(folder).resolve()),
            patch.object(boot_repairs, "ctl") as ctl,
        ):
            for name, body in boot_repairs.DROP.items():
                file = boot_repairs.file(name)
                file.parent.mkdir()
                file.write_text(body)
            file.write_text("operator edited")
            with self.assertRaisesRegex(RuntimeError, "Modified drop-in"):
                boot_repairs.undo()
            ctl.assert_not_called()
            for name in boot_repairs.DROP:
                self.assertTrue(boot_repairs.file(name).is_file())
            file.write_text(body)
            boot_repairs.undo()
            ctl.assert_any_call("daemon-reload")
            ctl.assert_any_call("enable", *boot_repairs.ISC)
            for name in boot_repairs.DROP:
                self.assertFalse(boot_repairs.file(name).exists())
