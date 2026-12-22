from pathlib import Path
import sys, unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from performance_snapshot import parse


class Snapshot(unittest.TestCase):
    def test_missing_sample_is_not_a_pass(self):
        for s in ("", "FAIL SystemExit\nPASS 1", "PASS 3", "minicpm_go warm True"):
            self.assertFalse(parse(s)["complete"])

    def test_paced_samples(self):
        t = """benchmark warm True first feedback 14 interactive 131 return ms 242 frames 25 error False
paced @next [4, 21, 38, 53]
paced @prev [5, 22, 38, 55]
received 438 discarded 0
calibrated ms 16.872
PASS 11
"""
        r = parse(t)
        self.assertEqual(r["paced_pages"]["interval_median_ms"], 17)
        self.assertEqual(r["paced_pages"]["interval_range_ms"], [15, 17])
        self.assertEqual(r["layer0"], {"received": 438, "discarded": 0})
        self.assertEqual(r["period_ms"], 16.872)

    def test_numeric_fields_only(self):
        t = """rust True
minicpm_go warm True first feedback 24 interactive 332 return ms 141 frames 15 error False
minicpm_go warm True first feedback 25 interactive 336 return ms 146 frames 15 error False
park cycle minicpm_go pid 358 interactive 1200 parked True
park cycle minicpm_go pid 358 interactive 193 parked False
@next [50, 72, 93]
unknown field
PASS 10
"""
        r = parse(t)
        self.assertEqual(r["apps"]["minicpm_go_warm"]["interactive_ms"], 334)
        self.assertEqual(r["resume_same_process_ms"], 193)
        self.assertNotIn("unknown", str(r))
        self.assertNotIn(
            "resume_same_process_ms", parse(t.replace("358 interactive 193", "567 interactive 193"))
        )
        self.assertFalse(parse(t + "FAIL SystemExit")["complete"])


if __name__ == "__main__":
    unittest.main()
