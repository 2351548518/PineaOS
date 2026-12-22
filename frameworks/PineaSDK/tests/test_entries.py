"""Exercise the actual board transaction on temporary, fabricated files only."""

import base64
import contextlib
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import types
import unittest
from unittest.mock import patch, MagicMock

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    import entries


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(data):
    return base64.b64encode(data).decode("ascii")


ENTRY = b"isolated SDK entry"
EXEC = b"#!/usr/local/bin/python3 -IB\n# isolated"
MARKER = b"restored original\n"
FIRST = "gesture_classifier"
SECOND = "human_pose_classifier"


class EntryTransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.apps = self.root / "apps"
        self.sdk = self.root / "apps16"
        self.desk = self.root / "desk"
        self.src = self.root / "source"
        self.write(self.desk / "session.py", b"session")
        self.write(self.src / "app/session.py", b"session")
        self.files, self.records = {}, {}
        self.modes, self.groups, self.native = {}, {}, {}
        self.readiness_override = None
        self.after_install = None
        self.prepare(FIRST)
        self.prepare(SECOND)

    def write(self, path, data):
        if self.root not in path.parents:
            raise ValueError("outside private test directory")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def prepare(self, name, size=None):
        native = name in entries.NATIVE_MODES
        primary = name if native else "main.py"
        files = {
            rel: (name + "/" + rel).encode() for rel in [primary, *entries.EXTRAS.get(name, [])]
        }
        if native:
            if size:
                files[name] = bytes(size)
            if name == "classifier":
                for rel in entries.EXTRAS[name]:
                    files[rel] = files[name]
            self.native[name] = sha(files[name])
            self.modes[self.apps / name / name] = entries.NATIVE_MODES[name]
        expected = {}
        for rel, data in files.items():
            self.write(self.apps / name / rel, data)
        for rel in [name + "/libapp.so", "sdk/pinea_runtime.py"]:
            self.write(self.sdk / rel, rel.encode())
            expected[rel] = sha(rel.encode())
        self.files[name] = files
        self.records[name] = {
            "files": {
                rel: {"raw": data, "sha": sha(data), "mode": entries.NATIVE_MODES.get(name, 0o644)}
                for rel, data in files.items()
            },
            "expected": expected,
            "entry": encoded(EXEC if native else ENTRY),
        }

    def install(self, path, data, permissions=0o644):
        self.assertIn(self.root, path.parents)
        self.assertTrue(path.parent.is_dir())
        path.write_bytes(data)
        self.modes[path] = permissions
        if self.after_install:
            self.after_install(path, data)

    def ready(self, name):
        return (
            (self.sdk / name / "libapp.so").is_file()
            and (self.sdk / "sdk/pinea_runtime.py").is_file()
            and not (self.sdk / name / "disabled").exists()
        )

    def verified(self, name):
        self.assertNotIn(name, self.native)
        data = (self.apps / name / "main.py").read_bytes()
        if data == ENTRY:
            if self.readiness_override:
                return self.readiness_override(name)
            return self.ready(name)
        return data == self.files[name]["main.py"]

    def verified_port(self, name):
        path = self.apps / name / name
        actual = sha(path.read_bytes())
        return actual == self.native[name] or (
            actual == sha(EXEC) and self.modes[path] == 0o755 and self.ready(name)
        )

    def run_transaction(self, mode, *names):
        # Simulate the board's root-owned modes on Windows or unprivileged CI.
        original_stat = Path.stat

        def board_stat(path, *args, **kwargs):
            st = original_stat(path, *args, **kwargs)
            if path != self.root and self.root not in path.parents:
                return st
            parts = list(st)
            parts[4] = 0
            parts[5] = self.groups.get(path, 0)
            parts[0] &= ~0o022
            if path in self.modes:
                parts[0] = (parts[0] & ~0o7777) | self.modes[path]
            return os.stat_result(parts)

        ns = types.SimpleNamespace
        modules = {
            "verify_buddy": ns(maintenance=contextlib.nullcontext),
            "activate": ns(idle=lambda: (12, "idle")),
            "install": ns(install=self.install, APP=self.desk, SRC=self.src),
            "session": ns(
                SDK_ENTRY=sha(ENTRY),
                SDK_ROOT=self.sdk,
                SDK_REPLACED=set(self.records),
                APPS=self.apps,
                sdk_ready=self.ready,
                verified=self.verified,
                SDK_NATIVE=self.native,
                SDK_EXEC=sha(EXEC),
                verified_port=self.verified_port,
            ),
        }
        records = {name: self.records[name] for name in names or (FIRST,)}
        if mode == "restore":
            records = {k: dict(files=v["files"], expected={}) for k, v in records.items()}
        wire = b"".join(entries.frames(mode, records))
        with (
            patch.dict(sys.modules, modules),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(sys, "stdin", ns(buffer=io.BytesIO(wire))),
            patch.object(sys, "excepthook"),
            patch.object(Path, "stat", board_stat),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            exec(compile(entries.RECEIVER + entries.REMOTE, "<isolated transaction>", "exec"), {})

    def check_original(self, name=FIRST):
        for rel, raw in self.files[name].items():
            self.assertEqual((self.apps / name / rel).read_bytes(), raw)

    def check_sdk(self, name=FIRST):
        self.assertEqual((self.apps / name / "main.py").read_bytes(), ENTRY)
        for rel in entries.EXTRAS[name]:
            self.assertFalse((self.apps / name / rel).exists())
        self.assertFalse((self.sdk / name / "disabled").exists())

    def test_repeat_activate_and_restore(self):
        keep = self.apps / FIRST / "user-data"
        self.write(keep, b"keep")
        for _ in range(2):
            self.run_transaction("check")
            self.run_transaction("replace")
            self.check_sdk()
            self.run_transaction("restore")
            self.check_original()
            self.assertEqual((self.sdk / FIRST / "disabled").read_bytes(), MARKER)
        self.assertEqual(keep.read_bytes(), b"keep")

    def test_missing_deployment_and_cache_directory(self):
        self.run_transaction("replace")
        (self.apps / FIRST / "__pycache__").rmdir()
        self.sdk.rename(self.root / "absent-release")
        self.run_transaction("restore")
        self.check_original()
        self.assertFalse(self.sdk.exists())

    def test_missing_library_and_bad_fingerprint(self):
        self.run_transaction("replace")
        (self.sdk / FIRST / "libapp.so").unlink()
        self.run_transaction("restore")
        self.check_original()
        flag = self.sdk / FIRST / "disabled"
        self.assertEqual(flag.read_bytes(), MARKER)
        with self.assertRaises(AssertionError):
            self.run_transaction("replace")
        self.check_original()
        self.assertEqual(flag.read_bytes(), MARKER)

    def test_rollback_new_helpers_and_marker_after_install_failure(self):
        self.run_transaction("replace")
        (self.apps / FIRST / "__pycache__").rmdir()

        def after(path, data):
            if path.name == "disabled":
                raise OSError("simulated interrupted fsync")

        self.after_install = after
        with self.assertRaises(OSError):
            self.run_transaction("restore")
        self.check_sdk()
        self.assertFalse((self.apps / FIRST / "__pycache__").exists())
        self.after_install = None
        self.run_transaction("restore")
        self.check_original()

    def test_activation_failure_restores_known_marker(self):
        self.run_transaction("replace")
        self.run_transaction("restore")
        self.readiness_override = lambda name: False
        with self.assertRaises(AssertionError):
            self.run_transaction("replace")
        self.check_original()
        self.assertEqual((self.sdk / FIRST / "disabled").read_bytes(), MARKER)

    def test_rollback_batch_on_second_failure(self):
        def after(path, data):
            if path == self.apps / SECOND / "main.py" and data == ENTRY:
                raise OSError("second app failed")

        self.after_install = after
        with self.assertRaises(OSError):
            self.run_transaction("replace", FIRST, SECOND)
        self.check_original(FIRST)
        self.check_original(SECOND)

    def test_foreign_files_before_and_during_transaction_preserved(self):
        self.run_transaction("replace")
        helper = self.apps / FIRST / "LinearSVC.py"
        self.write(helper, b"external")
        with self.assertRaises(AssertionError):
            self.run_transaction("restore")
        self.assertEqual(helper.read_bytes(), b"external")
        helper.unlink()

        def after(path, data):
            if path.name == "disabled":
                helper.write_bytes(b"during transaction")
                raise OSError("simulated error")

        self.after_install = after
        with self.assertRaisesRegex(RuntimeError, "preserved conflicting"):
            self.run_transaction("restore")
        self.assertEqual(helper.read_bytes(), b"during transaction")
        self.assertEqual((self.apps / FIRST / "main.py").read_bytes(), ENTRY)

    def test_unknown_marker_and_unexpected_launcher_are_never_changed(self):
        flag = self.sdk / FIRST / "disabled"
        self.write(flag, b"manual disable")
        with self.assertRaises(AssertionError):
            self.run_transaction("replace")
        self.check_original()
        self.assertEqual(flag.read_bytes(), b"manual disable")
        flag.unlink()
        entry = self.apps / FIRST / "main.py"
        entry.write_bytes(b"external launcher")
        with self.assertRaises(AssertionError):
            self.run_transaction("restore")
        self.assertEqual(entry.read_bytes(), b"external launcher")

    def test_corrupt_payload_rejected_before_writes(self):
        self.run_transaction("replace")
        self.records[FIRST]["files"]["main.py"]["raw"] = b"tampered"
        with self.assertRaises(ValueError):
            self.run_transaction("restore")
        self.check_sdk()

    def test_restore_package_requires_only_verified_backup(self):
        manifest = b"isolated manifest"
        self.write(self.root / "manifest.json", manifest)
        archive = self.root / "archive.tar.gz"
        hashes = {}
        with tarfile.open(archive, "w:gz") as ar:
            for rel, data in self.files[FIRST].items():
                path = f"maixapp/apps/{FIRST}/{rel}"
                info = tarfile.TarInfo(path)
                info.size = len(data)
                ar.addfile(info, io.BytesIO(data))
                hashes[path] = sha(data)
        with (
            patch.multiple(
                entries.backup_apps,
                DEST=self.root,
                NAME=archive.name,
                verify=lambda a, m: {"files": hashes},
            ),
            patch.multiple(entries, ROOT=self.root / "absent-source", PIN=sha(manifest)),
        ):
            result = entries.pack([FIRST], restore=True)[FIRST]
            self.assertNotIn("entry", result)
            self.assertEqual(result["expected"], {})
            self.assertEqual(set(result["files"]), set(self.files[FIRST]))

    def test_all_native_entries_permissions_and_no_registry_changes(self):
        keep = {}
        for name in entries.NATIVE_MODES:
            self.prepare(name)
            for rel in ("app.yaml", "main.py", "assets/icon.png"):
                path = self.apps / name / rel
                keep[path] = (name + "/unchanged/" + rel).encode()
                self.write(path, keep[path])
        self.run_transaction("check", *self.native)
        self.run_transaction("replace", *self.native)
        for name in self.native:
            exe = self.apps / name / name
            self.assertEqual(self.modes[exe], 0o755)
            self.assertEqual(exe.read_bytes(), EXEC)
        self.run_transaction("restore", *self.native)
        for name in self.native:
            exe = self.apps / name / name
            self.assertEqual(self.modes[exe], entries.NATIVE_MODES[name])
            self.assertEqual(sha(exe.read_bytes()), self.native[name])
        self.assertTrue(all(p.read_bytes() == data for p, data in keep.items()))

    def test_native_modes_and_digest_are_strict(self):
        name = "camera"
        self.prepare(name)
        exe = self.apps / name / name
        for permissions, gid in ((0o755, 0), (0o775, 9), (0o777, 0), (0o4775, 0)):
            self.modes[exe] = permissions
            self.groups[exe] = gid
            with self.assertRaises(AssertionError):
                self.run_transaction("replace", name)
        self.modes[exe], self.groups[exe] = 0o775, 0
        self.write(exe, b"modified")
        self.records[name]["files"][name]["sha"] = sha(b"modified")
        with self.assertRaises(AssertionError):
            self.run_transaction("replace", name)
        self.assertEqual(exe.read_bytes(), b"modified")
        self.modes[self.apps / FIRST / "main.py"] = 0o775
        with self.assertRaises(AssertionError):
            self.run_transaction("replace", FIRST)

    def test_native_rollback_preserves_exact_executable_mode(self):
        self.prepare("settings")
        self.prepare("find_blobs")

        def interrupt(path, data):
            if path.name == "find_blobs" and data == EXEC:
                raise OSError("synthetic interruption")

        self.after_install = interrupt
        with self.assertRaises(OSError):
            self.run_transaction("replace", "settings", "find_blobs")
        for name in self.native:
            self.check_original(name)
            self.assertEqual(self.modes[self.apps / name / name], entries.NATIVE_MODES[name])

    def test_native_6mb_restore_without_sdk(self):
        self.prepare("settings", size=6_066_984)
        self.run_transaction("replace", "settings")
        self.sdk.rename(self.root / "missing")
        self.run_transaction("restore", "settings")
        self.assertEqual(self.modes[self.apps / "settings/settings"], 0o775)
        self.check_original("settings")

    def test_benchmark_prunes_only_exact_snapshot_code(self):
        name = "benchmark"
        self.prepare(name)
        self.assertEqual(len(entries.EXTRAS[name]), 14)
        base = self.apps / name
        others = [
            "app.yaml",
            "assets/logo.png",
            "benchmarks/result.txt",
            "benchmarks/personal.py",
            "benchmarks/__pycache__/new.pyc",
        ]
        for rel in others:
            self.write(base / rel, b"user")
        for rel in ("benchmarks/widgets.py", "benchmarks/__pycache__/widgets.cpython-313.pyc"):
            self.write(base / rel, b"changed externally")
            with self.assertRaises(AssertionError):
                self.run_transaction("replace", name)
            self.assertEqual((base / rel).read_bytes(), b"changed externally")
            self.write(base / rel, self.files[name][rel])
        self.run_transaction("replace", name)
        self.check_sdk(name)
        self.assertTrue(all((base / rel).read_bytes() == b"user" for rel in others))
        self.run_transaction("restore", name)
        self.check_original(name)
        self.assertTrue(all((base / rel).read_bytes() == b"user" for rel in others))

    def test_benchmark_restore_rebuilds_only_required_parents(self):
        self.prepare("benchmark")
        self.run_transaction("replace", "benchmark")
        tree = self.apps / "benchmark/benchmarks"
        (tree / "__pycache__").rmdir()
        tree.rmdir()
        self.run_transaction("restore", "benchmark")
        self.check_original("benchmark")

    def test_known_python_shims_use_main_py(self):
        for name in ("imu_ahrs", "scan_qrcode", "yoloworld"):
            self.prepare(name)
            self.run_transaction("replace", name)
            self.assertEqual((self.apps / name / "main.py").read_bytes(), ENTRY)
            self.assertFalse((self.apps / name / name).exists())
            self.run_transaction("restore", name)
            self.check_original(name)

    def test_no_private_contents_in_source_or_console_and_bounded_chunks(self):
        self.prepare("settings", size=6_066_984)
        row = self.records["settings"]
        secret = b"private-marker-for-tests"
        row["files"]["settings"]["raw"] = secret + bytes(6_066_984)
        row["files"]["settings"]["sha"] = sha(row["files"]["settings"]["raw"])
        row.pop("entry")
        rows = {"settings": row}
        mock = MagicMock()
        socket = mock.open_session.return_value.__enter__.return_value
        socket.makefile.return_value.read.return_value = secret
        socket.recv_exit_status.return_value = 0
        log = io.StringIO()
        with patch.object(entries, "pack", return_value=rows), contextlib.redirect_stdout(log):
            entries.execute(mock, "restore", ["settings"], "/synthetic/desk")
        self.assertNotIn(secret.decode(), log.getvalue())
        self.assertNotIn(secret.decode(), socket.exec_command.call_args.args[0])
        chunks = [call.args[0] for call in socket.sendall.call_args_list]
        self.assertLessEqual(max(map(len, chunks)), 65536)
        self.assertGreater(sum(map(len, chunks)), 6_066_984)
        self.assertNotIn(secret, b"".join(entries.frames("check", rows)))
        self.assertNotIn(secret, b"".join(entries.frames("replace", rows)))

    def test_reject_truncated_trailing_or_large_data(self):
        wire = b"".join(entries.frames("restore", {FIRST: self.records[FIRST]}))
        for damaged in (wire[:-1], wire + b"x", (entries.MAX_HEADER + 1).to_bytes(4, "big")):
            with (
                patch.object(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(damaged))),
                patch.object(sys, "excepthook"),
                self.assertRaises((ValueError, EOFError)),
            ):
                exec(compile(entries.RECEIVER, "<bounded input>", "exec"), {})
        with patch.object(entries, "MAX_TOTAL", 3), self.assertRaises(ValueError):
            list(entries.frames("restore", self.records))

    def test_mismatched_or_unexpected_paths_refused(self):
        self.prepare("benchmark")
        files = self.records["benchmark"]["files"]
        files["app.yaml"] = files.pop("benchmarks/widgets.py")
        with self.assertRaises(AssertionError):
            self.run_transaction("replace", "benchmark")
        self.check_original("benchmark")


if __name__ == "__main__":
    unittest.main(verbosity=2)
