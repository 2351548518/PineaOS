"""Deterministic host tests. No real scheduling changes, fork or native library."""

from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import sched_probe as probe


class Scheduling(unittest.TestCase):
    def simulate(self, costs, slots, extra=0):
        now = 0
        costs = iter(costs)

        def wait(seconds):
            nonlocal now
            now += round(seconds * 1e9) + extra

        def draw(progress):
            nonlocal now
            self.assertTrue(0 < progress < 1)
            now += next(costs)

        return probe.measure(draw, probe.PERIOD, slots, lambda: now, wait)

    def test_absolute_deadlines_do_not_drift(self):
        costs = [1_000_000, 2_500_000, 1_500_000]
        wake, draw, missed = self.simulate(costs, 3, 75_000)
        self.assertEqual(wake, [75_000] * 3)
        self.assertEqual(draw, costs)
        self.assertEqual(missed, 0)

    def test_stalls_skip_expired_slots_including_last(self):
        costs = [2 * probe.PERIOD + 1, 1_000_000, 3 * probe.PERIOD]
        wake, draw, missed = self.simulate(costs, 5)
        self.assertEqual(wake, [0, 0, 0])
        self.assertEqual(draw, costs)
        self.assertEqual(missed, 3)
        self.assertEqual(self.simulate([1_000_000], 2, probe.PERIOD)[2], 1)

    def test_p95_and_background_rate_pool_both_passes(self):
        values = [v * 1_000_000 for v in range(1, 21)]
        trials = [(values[:10], [2_000_000] * 10, 0, 50), (values[10:], [2_000_000] * 10, 3, 70)]
        result = probe.summarize(trials, 12)
        self.assertEqual(result["frames"], 20)
        self.assertEqual(result["wake_p95_ms"], 19)
        self.assertEqual(result["total_p95_ms"], 21)
        self.assertEqual(result["wake_max_ms"], 20)
        self.assertEqual(result["missed"], 3)
        self.assertEqual(result["bg_ops_s"], round(120 * 1e9 / (24 * probe.PERIOD)))

    def test_parent_restores_affinity_and_reaps_on_draw_failure(self):
        with ExitStack() as ctx:

            def mock(owner, key, **kw):
                return ctx.enter_context(patch.object(owner, key, create=True, **kw))

            host, peer = MagicMock(), MagicMock()
            host.recv.return_value = b"ready"
            mock(probe.socket, "SOCK_SEQPACKET", new=5)
            mock(probe.socket, "AF_UNIX", new=1)
            mock(probe.socket, "socketpair", return_value=(host, peer))
            mock(probe.os, "fork", return_value=12345)
            mock(probe.os, "sched_getaffinity", return_value={0, 1})
            affinity = mock(probe.os, "sched_setaffinity")
            reap = mock(probe.os, "waitpid")
            mock(probe, "measure", side_effect=RuntimeError("render failed"))
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                probe.trial("main1_bg0", None, 32)
            self.assertEqual(affinity.call_args_list, [call(0, {1}), call(0, {0, 1})])
            reap.assert_called_once_with(12345, 0)

    def test_worker_only_lowers_own_priority_or_pins_itself(self):
        for mode in probe.CASES[1:]:
            with self.subTest(mode=mode), ExitStack() as ctx:

                def mock(owner, key, **kw):
                    return ctx.enter_context(patch.object(owner, key, create=True, **kw))

                mock(probe.signal, "SIGALRM", new=14)
                mock(probe.signal, "signal")
                alarm = mock(probe.signal, "alarm")
                nice = mock(probe.os, "nice")
                affinity = mock(probe.os, "sched_setaffinity")
                mock(probe.time, "monotonic_ns", side_effect=[0, 1, probe.PERIOD])
                peer = MagicMock()
                peer.recv.return_value = b"0"
                probe.worker(peer, mode, 1)
                self.assertEqual(nice.call_args_list, [call(8)] if mode == "bg_nice8" else [])
                self.assertEqual(
                    affinity.call_args_list, [call(0, {0})] if mode == "main1_bg0" else []
                )
                alarm.assert_called_once_with(2)
                self.assertEqual(peer.sendall.call_args_list, [call(b"ready"), call(b"1")])

    def test_balanced_order_and_budget(self):
        with (
            patch.object(probe.sys, "platform", "linux"),
            patch.object(probe.os, "sched_getaffinity", create=True, return_value={0, 1}),
            patch.object(probe, "synthetic_frame"),
            patch.object(probe, "trial", return_value=([1], [2], 0, 1)) as trial,
        ):
            data = probe.run(None)
            self.assertEqual(
                tuple(c.args[0] for c in trial.call_args_list), probe.CASES + probe.CASES[::-1]
            )
            self.assertEqual(data["slots_per_case"], 128)
            self.assertEqual(probe.run(None, True)["slots_per_case"], 32)
            with patch.object(probe.time, "monotonic", side_effect=[0, 17.1]):
                with self.assertRaises(TimeoutError):
                    probe.run(None, True)


if __name__ == "__main__":
    unittest.main()
