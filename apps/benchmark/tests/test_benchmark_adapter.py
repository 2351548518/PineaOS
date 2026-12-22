"""No Maix SDK or real benchmark module is used here."""

import os
import tempfile
from pathlib import Path
import subprocess
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import benchmark_adapter as bench


class BenchAdapterTests(unittest.TestCase):
    @staticmethod
    def image_stub():
        return NS(from_bytes=mock.Mock(), Fit=NS(FIT_COVER=0), Format=NS(FMT_RGB888=1))

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Path(root.name) / "history"
        mock.patch.object(bench, "_DATA", self.store).start()
        self.spawn = mock.patch.object(subprocess, "Popen").start()
        self.proc = self.spawn.return_value
        self.proc.poll.return_value = None
        self.addCleanup(mock.patch.stopall)
        self.a = bench.BenchmarkAdapter()
        self.addCleanup(self.a.close)

    def mock_process(self, mode="cv"):
        with mock.patch.object(os, "set_blocking"):
            self.assertEqual(self.a.request("benchmark_run", mode), ("bench_started", mode))
        self.spawn.assert_called_once()
        args, kwargs = self.spawn.call_args
        self.assertEqual(args[0][-4], mode)
        self.assertTrue(kwargs["start_new_session"])
        self.assertFalse(kwargs.get("shell", False))
        self.read_fd = mock.patch.object(os, "read", return_value=b"").start()

    def test_idle_and_invalid_jobs_launch_nothing(self):
        self.assertIsNone(self.a.read())
        for key, value in (("x", "cv"), ("benchmark_run", "../cv"), ("benchmark_run", "display")):
            self.assertEqual(self.a.request(key, value)[0], "bench_error")
        self.assertEqual(self.a.request("benchmark_stop", ""), ("bench_stopped", ""))
        self.a.close()
        self.assertEqual(self.a.request("benchmark_run", "cv"), ("bench_error", "closed"))
        self.spawn.assert_not_called()

    def test_pipe_frames_across_reads_and_nonzero_exit(self):
        self.mock_process()
        self.assertEqual(self.a.request("benchmark_run", "npu"), ("bench_error", "busy"))
        self.read_fd.side_effect = [b"bench_st", b"age\tOpenMV\nbench_row\ta\t1 ms\n", b"", b""]
        self.assertIsNone(self.a.read())
        self.assertEqual(self.a.read(), ("bench_stage", "OpenMV"))
        self.proc.poll.return_value = 1
        self.assertEqual(self.a.read(), ("bench_row", "a\t1 ms"))
        self.assertEqual(self.a.read(), ("bench_error", "failed"))
        self.assertIsNone(self.a.read())

    def test_stop_escalates_only_for_own_process(self):
        self.mock_process("npu")
        self.assertEqual(self.a.request("benchmark_stop", ""), ("bench_stopping", ""))
        self.proc.terminate.assert_called_once()
        self.a._stopping -= 1
        self.assertIsNone(self.a.read())
        self.proc.kill.assert_called_once()
        self.proc.poll.return_value = -9
        self.assertEqual(self.a.read(), ("bench_stopped", ""))
        self.assertIsNone(self.a.read())

    def test_timeout_reaps_process(self):
        self.mock_process("stress")
        self.a._deadline = 0
        self.assertIsNone(self.a.read())
        self.proc.terminate.assert_called_once()
        self.proc.poll.return_value = -15
        self.assertEqual(self.a.read(), ("bench_error", "timeout"))

    def test_close_forces_bounded_shutdown(self):
        self.mock_process()
        self.proc.wait.side_effect = [subprocess.TimeoutExpired("fake", 0.35), -9]
        self.a.close()
        self.a.close()
        self.proc.terminate.assert_called_once()
        self.proc.kill.assert_called_once()
        self.assertIsNone(self.a.read())

    def test_managed_display_worker_emits_without_spawning(self):
        self.a.display = object()

        def simulate(display, cancel, emit):
            self.assertIs(display, self.a.display)
            emit("bench_row", "show 640x480\t40 ms")

        with mock.patch.object(bench, "_show_benchmark", simulate):
            self.a.request("benchmark_run", "display")
            self.a._thread.join(timeout=1)
            self.assertEqual(self.a.read(), ("bench_row", "show 640x480\t40 ms"))
            key, value = self.a.read()
            self.assertEqual(key, "bench_done")
            self.assertTrue(value.isdigit())
            self.assertEqual(bench._records()[0]["rows"], ["show 640x480\t40 ms"])
        self.spawn.assert_not_called()

    def test_display_stop_joins_before_return(self):
        self.a.display = object()

        def simulate(display, cancel, emit):
            cancel.wait(2)

        with mock.patch.object(bench, "_show_benchmark", simulate):
            self.a.request("benchmark_run", "display")
            thread = self.a._thread
            self.a.close()
            self.assertFalse(thread.is_alive())

    def test_history_read_without_side_effect_and_bounded_atomic_export(self):
        self.assertEqual(self.a.request("benchmark_history", ""), ("bench_history", ""))
        self.assertFalse(self.store.exists())
        for i in range(19):
            id_ = bench._save("cpu", "12 runs", ["=x\t0.5 ms", "CRC32\t1.03 ms"], i)
        history = self.a.request("benchmark_history", "")
        self.assertEqual(len(history[1].splitlines()), 16)
        self.assertIn("CRC32\t1.03 ms", self.a.request("benchmark_record", id_)[1])
        kind, path = self.a.request("benchmark_export", id_)
        self.assertEqual(kind, "bench_export")
        csv = Path(path).read_text(encoding="utf-8-sig")
        self.assertIn("'=x", csv)
        self.assertIn("PineaBench v2", csv)
        self.assertEqual(self.a.request("benchmark_export", "../bad")[0], "bench_history_error")
        self.spawn.assert_not_called()

    def test_short_probe_has_no_record(self):
        self.a._short = True
        self.mock_process("cpu")
        self.assertEqual(self.spawn.call_args.args[0][-1], "short")
        self.read_fd.side_effect = [b"bench_row\tCPU\t45 ms\n", b""]
        self.proc.poll.return_value = 0
        self.assertEqual(self.a.read()[0], "bench_row")
        self.assertEqual(self.a.read(), ("bench_done", ""))
        self.assertFalse(self.store.exists())

    def test_temperature_guard_blocks_hot_or_invalid_sensor(self):
        for reading, initial, reason in (
            (70, True, "hot"),
            (75, False, "thermal"),
            (float("nan"), False, "sensor"),
            (32000, False, "sensor"),
        ):
            with mock.patch.dict(
                sys.modules, {"maix": NS(sys=NS(cpu_temp=lambda: {"cpu": reading}))}
            ):
                with self.assertRaisesRegex(bench._Fault, reason):
                    bench._temperature(initial)

    def test_measure_excludes_warmup_and_preparation(self):
        prep = mock.Mock(return_value=1)
        fn = mock.Mock()
        with (
            mock.patch.object(bench, "_temperature", return_value=40),
            mock.patch.object(
                bench.time, "perf_counter_ns", side_effect=[0, 999999999, 0, 1000000, 0, 3000000]
            ),
        ):
            self.assertEqual(bench._measure(fn, 2, prep), 2)
        self.assertEqual(prep.call_count, 3)
        self.assertEqual(fn.call_count, 3)

    def test_steady_rate_has_hard_iteration_bound(self):
        detector = mock.Mock()
        pic = mock.Mock()
        stub = NS(nn=NS(YOLO11=mock.Mock(return_value=detector)), image=self.image_stub(), sys=NS())
        emit = mock.Mock()
        with (
            mock.patch.dict(sys.modules, {"maix": stub}),
            mock.patch.object(bench, "_temperature", return_value=52),
            mock.patch.object(bench.time, "sleep"),
            mock.patch.object(bench.time, "monotonic", return_value=1),
        ):
            bench._steady(emit, True)
        self.assertEqual(detector.detect.call_count, 3)
        rows = [c.args[1] for c in emit.call_args_list if c.args[0] == "bench_row"]
        self.assertEqual(len(rows), 8)
        self.assertIn("52.0", rows[1])
        self.assertIn("缺测", rows[2])
        self.assertIn("缺测", rows[3])

    def test_steady_reads_per_window_and_exports_summary(self):
        detector = mock.Mock()
        board = NS(
            cpu_usage=mock.Mock(side_effect=[{"cpu": 99}] + [{"cpu": 10}] * 4 + [{"cpu": 30}] * 4),
            npu_usage=mock.Mock(side_effect=[{}, {}] + [{"npu": 0}] * 6 + [{"npu": 70}]),
            cpu_freq=lambda: {"cpu0": 1200000000},
            npu_freq=lambda: {"npu0": 800000000},
        )
        stub = NS(nn=NS(YOLO11=lambda **kw: detector), image=self.image_stub(), sys=board)
        now = [0.0]

        def advance(t):
            now[0] += t

        events = []
        with (
            mock.patch.dict(sys.modules, {"maix": stub}),
            mock.patch.object(bench, "_temperature", return_value=51),
            mock.patch.object(bench.time, "sleep", advance),
            mock.patch.object(bench.time, "monotonic", side_effect=lambda: now[0]),
            mock.patch.object(bench.time, "perf_counter_ns", side_effect=[0, 2000000] * 80),
        ):
            bench._steady(lambda k, v: events.append((k, v)), False)
        self.assertEqual(detector.detect.call_count, 80)
        self.assertEqual(board.cpu_usage.call_count, 9)
        rows = [v for k, v in events if k == "bench_row"]
        self.assertEqual(len(rows), 29)
        self.assertIn("2.00 / 2.00 ms", rows[0])
        self.assertIn("10.0/s", rows[1])
        self.assertIn("20.0% / 30.0%", rows[2])
        self.assertIn("(7/8)", rows[3])
        self.assertIn("10.0% / 70.0%", rows[3])
        self.assertIn("1200 / 800", rows[-1])
        id_ = bench._save("stress", events[0][1], rows, 8050)
        kind, path = self.a.request("benchmark_export", id_)
        self.assertEqual(kind, "bench_export")
        csv = Path(path).read_text(encoding="utf-8-sig")
        for item in ("汇总", "P95", "10.0% / 70.0%", "合成图 v1", "第 8 窗", "1200 / 800"):
            self.assertIn(item, csv)

    def test_telemetry_never_invents_load(self):
        board = NS(
            cpu_usage=lambda: {"cpu": float("nan")},
            npu_usage=lambda: {"npu": 105},
            cpu_freq=mock.Mock(side_effect=RuntimeError),
            npu_freq=lambda: {"npu0": -1},
        )
        with mock.patch.dict(sys.modules, {"maix": NS(sys=board)}):
            self.assertEqual(bench._telemetry(), (None,) * 4)

    def test_synthetic_pixels_and_qr(self):
        raw, qr = bench._pixels(), bench._pixels(qr=True)
        self.assertEqual(len(raw), 640 * 480 * 3)
        self.assertEqual(len(qr), len(raw))
        self.assertNotEqual(raw, qr)
        self.assertEqual(bench._pixels(), raw)
        self.assertEqual(set(qr), {0, 255})
        self.assertIn(b"\xe8\x24\x14" * 128, raw)
        self.assertEqual(qr[: 60 * 640 * 3], b"\xff" * (60 * 640 * 3))

    def test_qr_fixture_decodes_at_both_sizes_if_available(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("optional host QR decoder unavailable")
        if not hasattr(cv2, "QRCodeDetector"):
            self.skipTest("host OpenCV lacks QRCodeDetector")
        img = np.frombuffer(bench._pixels(True), dtype=np.uint8).reshape(480, 640, 3)
        for dim in ((640, 480), (320, 240)):
            decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(cv2.resize(img, dim))
            self.assertEqual(decoded, "PINEA-QR-TEST")

    def test_long_run_never_calls_above_guard(self):
        op = mock.Mock()
        with mock.patch.object(bench, "_temperature", side_effect=bench._Fault("thermal")):
            with self.assertRaisesRegex(bench._Fault, "thermal"):
                bench._measure(op, 10)
        op.assert_not_called()

    def test_npu_uses_detector_and_forward_without_opening_camera(self):
        detector = mock.Mock()
        pic = mock.Mock()
        net = mock.Mock()
        layer = NS(name="frame", shape=[1, 3, 320, 320], dtype="u8")
        net.inputs_info.return_value = [layer]
        stub = NS(
            nn=NS(YOLO11=mock.Mock(return_value=detector), NN=mock.Mock(return_value=net)),
            image=self.image_stub(),
            tensor=NS(Tensors=mock.Mock(), DType=NS(FLOAT32="float")),
        )
        emit = mock.Mock()
        with (
            mock.patch.dict(sys.modules, {"maix": stub}),
            mock.patch.object(bench, "_temperature", return_value=52),
            mock.patch.object(Path, "is_file", return_value=True),
        ):
            bench._npu(emit, True)
        self.assertEqual(detector.detect.call_count, 3)
        self.assertEqual(net.forward.call_count, 3)
        self.assertEqual(sum(c.args[0] == "bench_row" for c in emit.call_args_list), 2)

    def test_cv_short_only_local_samples(self):
        image = mock.Mock()
        cv = mock.Mock()
        emit = mock.Mock()
        with (
            mock.patch.dict(sys.modules, {"maix": NS(image=image), "cv2": cv}),
            mock.patch.object(bench, "_temperature", return_value=52),
        ):
            bench._cv(emit, True)
        image.load.assert_not_called()
        image.from_bytes.assert_called_once_with(
            640, 480, image.Format.FMT_RGB888, bench._pixels(), copy=True
        )
        self.assertEqual(cv.findContours.call_count, 3)
        self.assertEqual(sum(c.args[0] == "bench_row" for c in emit.call_args_list), 6)

    def test_full_cv_runs_both_qr_paths_without_load(self):
        image = mock.Mock()
        emit = mock.Mock()
        with (
            mock.patch.dict(sys.modules, {"maix": NS(image=image), "cv2": mock.Mock()}),
            mock.patch.object(bench, "_temperature", return_value=52),
        ):
            bench._cv(emit, False)
        image.load.assert_not_called()
        self.assertEqual(image.from_bytes.call_count, 2)
        self.assertEqual(image.from_bytes.call_args.args[3], bench._pixels(True))
        self.assertEqual(image.from_bytes.return_value.find_qrcodes.call_count, 12)
        self.assertEqual(image.QRCodeDetector.return_value.detect.call_count, 24)


if __name__ == "__main__":
    unittest.main()
