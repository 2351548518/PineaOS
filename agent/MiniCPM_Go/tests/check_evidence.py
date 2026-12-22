"""Board-only offline falsification of passing public UI trials, read-only.
No API use, no UI commands, no real conversation history.
"""

import importlib
import json
from pathlib import Path
import re
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES
from audit_business import read


def check(db):
    audit = json.loads((HERE.parent / "audit67.json").read_text())
    accepted = rejected = 0
    for item in audit["records"]:
        name = item["suite"]
        if name not in {
            "selectors67",
            "preview67",
            "business67",
            "album67",
            "follow67",
            "depth67",
            "pairs67",
            "reverse67",
            "selected67",
        }:
            continue
        mod = importlib.import_module(MODULES[name])
        trial = mod.CASES[item["case"] - 1]
        if trial.question or item["outcome"] != "ok":
            continue
        tag = "独立验收 64 " + name + "-" + item["cohort"]
        origin, obs = read(db, item["job"], tag)
        assert (
            origin[-1] == tag and origin[4] == "agent-goal " + trial.prompt and origin[1] == "done"
        )
        assert obs["digest"] == item["digest"] and obs["receipts"] == item["receipts"]
        data = dict(
            index=item["case"],
            answer=origin[2],
            trace=origin[3],
            steps=obs["steps"],
            foreground=item["foreground"],
            question="",
        )
        mod.grade(**data)
        accepted += 1
        bad = [dict(answer="未知"), dict(foreground=[]), dict(steps=data["steps"][:-1])]
        if len(item["foreground"]) > 1:
            bad.append(dict(foreground=item["foreground"][::-1]))
        if any(r["op"] == "tap_control" for r in item["receipts"]):
            trace, count = re.subn(r"(?m)^tap_control → (.*)$", "", origin[3], count=1)
            assert count == 1
            bad.append(dict(trace=trace))
        for change in bad:
            try:
                mod.grade(**(data | change))
            except AssertionError:
                rejected += 1
                continue
            raise ValueError((item["job"], list(change)))
    assert accepted > 0
    print(json.dumps(dict(replayed=accepted, corruptions_rejected=rejected)))


if __name__ == "__main__":
    if not (__debug__ and sys.flags.isolated):
        raise SystemExit(2)
    with sqlite3.connect("file:/var/lib/minicpm-go/go.db?mode=ro", uri=True) as db:
        check(db)
