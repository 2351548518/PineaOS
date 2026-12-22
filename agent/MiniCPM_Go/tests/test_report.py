"""Keep independent tasks, release receipts, and the additional pair separate."""

from pathlib import Path
import json
import tempfile
import unittest

from tools import report_blind as scores


class ReleaseAudit(unittest.TestCase):
    def setUp(self):
        buf = tempfile.TemporaryDirectory()
        self.addCleanup(buf.cleanup)
        self.root = Path(buf.name)
        self.seq = 0
        self.session = 0
        for name, digest in scores.DIGESTS.items():
            cases = scores.run_path(str(Path(__file__).with_name(scores.suite_file(name))))["CASES"]
            batch = "candidate" if name == "novel64" else "chat64e"
            old = "chat64e"
            if name in ("blind65", "unseen65"):
                old = "chat65" if name == "blind65" else "chat65b"
                batch = "baseline"
            for stage, key in [(old, batch), ("chat65d", "chat65d")]:
                self.session += 1
                path = self.root / stage / name / f"{name}-{key}.jsonl"
                path.parent.mkdir(parents=True)
                path.with_suffix(".json").write_text(
                    json.dumps(dict(sid=self.session, suite=digest))
                )
                with path.open("w", encoding="utf8") as output:
                    for idx in range(1, len(cases) + 1):
                        self.seq += 1
                        outcome = "ok" if idx != 1 or stage == "chat65d" else "wrong-answer"
                        print(
                            json.dumps(
                                dict(
                                    case=idx,
                                    batch=path.stem,
                                    state="done",
                                    outcome=outcome,
                                    job=self.seq,
                                    posts=1,
                                    total=idx,
                                )
                            ),
                            file=output,
                        )
        for stage in ("chat64e", "chat65d"):
            folder = self.root / stage
            for case in scores.MEDIA:
                self.seq += 1
                (folder / f"release-{case}.log").write_text(
                    f"start {case} job {self.seq}\n{case} done steps []\nrestored previous session\nPASS {case} ok\n"
                )
            with (folder / "release-files.log").open("w") as output:
                for case in scores.FILES:
                    self.seq += 1
                    state = "failed" if case == "conflict" else "done"
                    print(f"{case} {self.seq} {state} posts 1 tools [] PASS", file=output)
                print("restored original session", file=output)

    def test_excludes_later_baseline(self):
        scored = scores.report(self.root, "chat65d")
        self.assertEqual((scored["previous"], scored["candidate"], scored["n"]), (50, 55, 55))
        self.assertEqual(scored["slices"]["multi_app"]["n"], 10)
        self.assertEqual(scored["additional_65_to_65d"]["batches"][1]["pass"], 6)

    def test_no_interchange_of_six_task_suites(self):
        for path in self.root.glob("*/holdback64/*.json"):
            row = json.loads(path.read_text())
            row["suite"] = scores.DIGESTS["novel64"]
            path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "unexpected suite"):
            scores.report(self.root, "chat65d")

    def test_no_interrupted_row_without_ledger(self):
        path = self.root / "chat65d/holdback64/holdback64-chat65d.jsonl"
        rows = path.read_text().splitlines()
        row = json.loads(rows.pop())
        del row["posts"], row["total"]
        row.update(outcome="unplanned-tool", state="failed")
        path.write_text("\n".join(rows + [json.dumps(row)]) + "\n")
        with self.assertRaisesRegex(ValueError, "missing receipts"):
            scores.report(self.root, "chat65d")
