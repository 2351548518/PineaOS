"""Mocked selector, native reader lease, single-use touch dispatch."""

from contextlib import contextmanager
from pathlib import Path
import hashlib
import tempfile
import sys
import unittest
from unittest.mock import patch, Mock, mock_open

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1] / "app"),
    str(Path(__file__).resolve().parent),
]
import gesture_runner as runner
import observe
import gestures
from test_observe import menu, screen


class SelectorTests(unittest.TestCase):
    def test_native_desktop_is_only_an_observed_owner(self):
        exe = "/usr/local/libexec/pineadesk/frontend21"
        args = [exe, "/maixapp/apps/pinea_desk/main.py", "--session"]
        self.assertTrue(runner.matches("pinea_desk", "/", exe, args))
        for cwd, path, argv in (
            ("/tmp", exe, args),
            ("/", exe + " (deleted)", args),
            ("/", exe, args + ["other"]),
            ("/", exe, args[:-1]),
            ("/", "/tmp/frontend21", args),
        ):
            self.assertFalse(runner.matches("pinea_desk", cwd, path, argv))
        self.assertFalse(runner.matches("benchmark", "/", exe, args))
        self.assertNotIn("pinea_desk", gestures.PROFILES)

    def test_only_standalone_client_is_a_target(self):
        folder = "/maixapp/apps/benchmark"
        py = "/usr/local/bin/python3.13"
        args = ["/usr/local/bin/python3", "-B", folder + "/main.py"]
        self.assertTrue(runner.matches("benchmark", folder, py, args))
        for bad in (
            args + ["extra"],
            [py, "-B", "/maixapp/apps/pinea_desk/client.py", "benchmark"],
            [py, "-I", "-B", "/maixapp/apps/pinea_desk/main.py", "--session"],
        ):
            self.assertFalse(runner.matches("benchmark", folder, py, bad))
        self.assertFalse(runner.matches("benchmark", "/", py, args))
        self.assertFalse(runner.matches("benchmark", folder, folder + "/benchmark", []))

    def test_no_raw_taps_on_history_start_confirmation_or_arbitrary_points(self):
        mode = gestures.PRESETS["mode"][2][0]
        for row in ([24, 24], [500, 48], [470, 425], [570, 366], [524, 270], [120, 450, 505, 390]):
            self.assertRaises(ValueError, gestures.validate, "benchmark", [row])
            self.assertRaises(ValueError, gestures.validate_operator, "benchmark", row)
        self.assertRaises(ValueError, gestures.validate, "benchmark", [mode, mode])
        self.assertTrue(gestures.validate("benchmark", [mode]))

    def test_release_matches_local_bundle_when_available(self):
        base = Path(__file__).resolve().parents[3] / "apps/benchmark"
        if not (base / "build/libapp.so").is_file():
            self.skipTest("no local SDK build")
        for name, allowed in (
            (
                "build/libapp.so",
                (observe.BENCH_SO, observe.BENCH_PORTABLE_SO, observe.BENCH_MODULAR_SO),
            ),
            ("app/main.py", (observe.BENCHMARK,)),
            ("app/benchmark_adapter.py", (observe.BENCH_ADAPTER,)),
        ):
            self.assertIn(hashlib.sha256((base / name).read_bytes()).hexdigest(), allowed)

    def test_portable_pin_applies_only_to_reviewed_binary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "libapp.so"
            pins = (hashlib.sha256(b"old").hexdigest(), hashlib.sha256(b"new").hexdigest())
            for content in (b"old", b"new"):
                path.write_bytes(content)
                observe.verify_file(path, pins)
            with self.assertRaises(ValueError):
                observe.verify_file(path, pins[0])
            path.write_bytes(b"new+")
            with self.assertRaises(ValueError):
                observe.verify_file(path, pins)

    def test_guard_checks_loaded_file_and_rejects_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "rust-test"
            (root / "benchmark").mkdir(parents=True)
            (root / "sdk").mkdir()
            paths = (
                root / "main.py",
                root / "benchmark/libapp.so",
                root / "benchmark/benchmark_adapter.py",
                root / "sdk/pinea_runtime.py",
            )
            for p in paths:
                p.write_bytes(b"current")

            def stamp(p, directory=False):
                st = p.stat()
                return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

            live = Mock()
            live.parent = root.parent
            live.resolve.return_value = root
            live.lstat.return_value.st_uid = 0
            so = paths[1]

            def mapped(inode):
                return mock_open(read_data=f"0000-1000 r-xp 0000 08:01 {inode} {so}\n")

            digest = hashlib.sha256(b"current").hexdigest()
            with (
                patch.multiple(
                    observe,
                    ENTRY=paths[0],
                    LIVE=live,
                    BENCH_SO=digest,
                    BENCHMARK=digest,
                    BENCH_ADAPTER=digest,
                ),
                patch("operator_scope.trusted", side_effect=stamp),
            ):
                with patch("builtins.open", mapped(so.stat().st_ino + 1)):
                    self.assertRaises(ValueError, observe.benchmark_guard, 1234)
                with patch("builtins.open", mapped(so.stat().st_ino)):
                    check = observe.benchmark_guard(1234)
                    check()
                    paths[2].write_bytes(b"changed")
                    self.assertRaises(ValueError, check)
                    self.assertRaises(ValueError, observe.benchmark_guard, 1234)

    def drive(self, change=1, invalid=False, mismatch=False):
        self.sent = []
        self.notes = []
        who = (521, 123)
        now = [0]

        def capture():
            if invalid:
                return screen(0)
            n = change if self.sent else 0
            return menu(n, n)

        def send(fd, points, duration, allowed):
            self.assertTrue(allowed())
            self.sent.append(points)

        @contextmanager
        def read(*a):
            yield capture

        def sleep(delta):
            now[0] += delta

        def owner(target):
            if target == "benchmark":
                return who
            if target == "pinea_desk" and len(self.sent) == 2:
                return (567, 42)

        with (
            patch.object(runner, "identity", return_value=who),
            patch.object(runner, "only", side_effect=owner),
            patch.object(runner, "verify"),
            patch.object(runner, "pressed", return_value=False),
            patch.object(runner, "dispatch", side_effect=send),
            patch.object(observe, "reader", read),
            patch.object(
                observe,
                "benchmark_guard",
                side_effect=ValueError("shim changed") if mismatch else None,
            ),
            patch.object(runner.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(runner.time, "sleep", side_effect=sleep),
            patch.object(Path, "read_text", return_value=" layer0 info "),
            patch("builtins.open", mock_open()),
            patch.object(observe, "infer", side_effect=AssertionError("no cloud")),
        ):
            return runner.run(
                "benchmark", gestures.PRESETS["mode"][2], lambda m, n: self.notes.append(m)
            )

    def test_visible_change_required_for_return(self):
        self.assertEqual(self.drive(), (521, 123))
        self.assertEqual(self.sent, [gestures.path_for(r) for r in gestures.PRESETS["mode"][2]])
        for step in (0, 2):
            self.assertRaises(ValueError, self.drive, step)
            self.assertEqual(len(self.sent), 1)

    def test_no_touch_for_unrecognised_or_wrong_build(self):
        self.assertRaises(ValueError, self.drive, invalid=True)
        self.assertFalse(self.sent)
        self.assertRaises(ValueError, self.drive, mismatch=True)
        self.assertFalse(self.sent)


if __name__ == "__main__":
    unittest.main()
