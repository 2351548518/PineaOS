"""Offline ledger, isolation and timing checks using synthetic redacted receipts."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location(
    "audit64", Path(__file__).resolve().parents[1] / "tools" / "audit_results.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
SUITE = {size: digest for digest, size in audit.SUITES.items()}


def result(i, job, posts, total=None, **fields):
    row = dict(
        case=i,
        job=job,
        outcome="ok",
        state="done",
        posts=posts,
        total=posts if total is None else total,
    )
    row.update(fields)
    return row


def stopped(i, job):
    return dict(case=i, job=job, outcome="unplanned-tool")


class Audit64(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def batch(self, rows, name="first", sid="11", size=6):
        path = self.root / (name + ".jsonl")
        path.with_suffix(".json").write_text(
            json.dumps(dict(suite=SUITE[size], sid=sid)), encoding="utf8"
        )
        path.write_text(
            "".join(json.dumps(dict(batch=name, **r)) + "\n" for r in rows), encoding="utf8"
        )
        return path

    def summary(self, path):
        return audit.compare([path])["batches"][0]

    def test_independent_sessions_and_jobs(self):
        first = self.batch([result(1, 41, 1)])
        second = self.batch([result(1, 42, 2)], "second", 11)
        with self.assertRaisesRegex(ValueError, "reused session"):
            audit.compare([first, second])
        second = self.batch([result(1, 41, 2)], "second", "12")
        with self.assertRaisesRegex(ValueError, "reused job"):
            audit.compare([first, second])
        second = self.batch([result(1, 42, 2)], "second", "12", size=10)
        with self.assertRaisesRegex(ValueError, "different suites"):
            audit.compare([first, second])

    def test_caps_for_every_case(self):
        for n, ten in ((6, (5, 6)), (10, (5, 6, 8, 10)), (15, (5, 6, 11, 14))):
            for i in range(1, n + 1):
                limit = 10 if i in ten else 8
                self.assertEqual(
                    self.summary(self.batch([result(i, 41, limit)], size=n))["posts"], limit
                )
                with self.assertRaisesRegex(ValueError, "post count"):
                    self.summary(self.batch([result(i, 41, limit + 1)], size=n))

    def test_zero_requests(self):
        with self.assertRaisesRegex(ValueError, "unconfirmed completion"):
            self.summary(self.batch([result(1, 41, 0)]))
        summary = self.summary(self.batch([result(1, 41, 0, outcome="transport", state="failed")]))
        self.assertEqual(summary["zero_posts"], [1])
        self.assertEqual(summary["incomplete"], 1)

    def test_partial_and_resumed(self):
        rows = [
            result(1, 41, 1, elapsed=2.25),
            dict(attempted=1, passed=1, held=5, unverified=0, cap=52, posts=1),
        ]
        self.assertTrue(self.summary(self.batch(rows))["final_summary"])
        rows.append(result(2, 42, 2, 3, outcome="wrong-answer", elapsed=7))
        summary = self.summary(self.batch(rows))
        self.assertFalse(summary["final_summary"])
        self.assertEqual(summary["missing_cases"], [3, 4, 5, 6])
        self.assertEqual((summary["timed"], summary["passed_timed"]), (2, 1))
        self.assertEqual((summary["median_s"], summary["passed_median_s"]), (4.62, 2.25))
        self.assertEqual(summary["done_unverified"], 1)
        rows.append(dict(attempted=2, passed=2, cap=52, posts=3))
        with self.assertRaisesRegex(ValueError, "summary mismatch"):
            self.summary(self.batch(rows))

    def test_empty_and_unmeasured(self):
        empty = self.summary(self.batch([]))
        self.assertEqual(empty["missing"], 6)
        self.assertIsNone(empty["median_s"])
        summary = self.summary(self.batch([result(1, 41, 2, elapsed=None), result(2, 42, 1, 3)]))
        self.assertEqual(summary["missing_elapsed"], 2)
        self.assertIsNone(summary["passed_median_s"])
        for bad in (-1, True, float("inf"), float("nan")):
            with self.assertRaisesRegex(ValueError, "duration"):
                self.summary(self.batch([result(1, 41, 1, elapsed=bad)]))

    def test_missing_sidecar(self):
        rows = [result(1, 41, 1), stopped(2, 42)]
        summary = self.summary(self.batch(rows))
        self.assertEqual(summary["missing_ledger"], [2])
        self.assertIsNone(summary["posts"])
        self.assertEqual((summary["posts_lower"], summary["posts_upper"]), (1, 9))
        with self.assertRaisesRegex(ValueError, "non-contiguous"):
            self.summary(self.batch(rows + [result(3, 43, 1, 11)]))

    def test_single_multi_and_per_job(self):
        extra = [dict(job=41, posts=1, state="failed"), dict(job=42, posts=3, state="failed")]
        for mode in ("array", "jsonl", "per-job", "mixed"):
            path = self.batch([stopped(1, 41), stopped(2, 42), result(3, 43, 2, 6)], mode)
            if mode in ("array", "jsonl"):
                text = json.dumps(extra) if mode == "array" else "\n".join(map(json.dumps, extra))
                path.with_suffix(".ledger").write_text(text, encoding="utf8")
            else:
                suffix = ".41.ledger" if mode == "per-job" else ".ledger"
                path.with_suffix(suffix).write_text(json.dumps(extra[0]), encoding="utf8")
                path.with_suffix(".42.ledger").write_text(json.dumps(extra[1]), encoding="utf8")
            summary = self.summary(path)
            self.assertEqual(
                (summary["posts"], summary["supplemented"], summary["incomplete"]), (6, 2, 2)
            )
            meta, rows, jobs, total = audit.audit(path)
            self.assertEqual(
                (meta["sid"], rows[2]["total"], jobs, total), ("11", 4, {41, 42, 43}, 6)
            )

    def test_conflicting_or_foreign_supplement(self):
        path = self.batch([stopped(1, 41)])
        extra = dict(job=41, state="failed", posts=2)
        path.with_suffix(".ledger").write_text(json.dumps(extra), encoding="utf8")
        for field, value in (("job", 42), ("posts", 4), ("sid", 12), ("batch", "other")):
            path.with_suffix(".41.ledger").write_text(
                json.dumps({**extra, field: value}), encoding="utf8"
            )
            with self.assertRaises(ValueError):
                self.summary(path)


if __name__ == "__main__":
    unittest.main()
