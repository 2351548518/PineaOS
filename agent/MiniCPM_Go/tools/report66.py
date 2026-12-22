"""Offline paired review of the first attempts, including unsuccessful jobs."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import sys

GENERAL = "58b801a283a25e65c78993135daa580888c249c078ba958096ea64c7d4e49470"
APPS = "43ae7c5b4b5a6d9ea941ba4f6efca80c28c11e03bed8a32f86a515cb97ed9b3c"
GRADER = "ac563e1cdaf26adacf4374041cde4592c946067712683f447049897a8fa2c4d1"


def read(file):
    return json.loads(file.read_text(encoding="utf8"))


def verify(root, stage, seen):
    tests = Path(__file__).resolve().parents[1]/"tests"
    for test, pin in (("generalize66", GENERAL), ("apps66", GRADER)):
        assert hashlib.sha256((tests/(test+".py")).read_bytes()).hexdigest()==pin
    rows = []
    parent = root/"generalize66"/stage
    for case in range(1, 12):
        marker = read(parent / f"{case:02d}.start")
        row = read(parent / f"{case:02d}.json")
        assert marker["suite"] == GENERAL and marker["batch"]==stage and marker["case"]==row["case"]==case
        assert 0 <= row["posts"] <= marker["cap"] and row["category"] in ("language","script","repair")
        if row["outcome"]=="ok":
            assert row["answer"] and row["evidence"]
        rows.append(row)
    batch = "apps66-"+stage
    folder = root/"apps66"
    meta = read(folder/(batch+".json"))
    assert meta["suite"]==APPS
    groups = [json.loads(s) for s in (folder/(batch+".jsonl")).read_text(encoding="utf8").splitlines()]
    summary = groups.pop()
    audit = read(root/("audit-"+stage+".json"))
    assert audit["batch"]==summary["batch"]==batch and len(groups)==len(audit["cases"])==summary["attempted"]==8
    assert summary["held"]==0 and summary["passed"]==audit["passed"]==sum(r["outcome"]=="ok" for r in groups)
    total=0
    for i,(r,a) in enumerate(zip(groups,audit["cases"]),1):
        assert r["case"]==a["case"]==i and r["batch"]==batch and r["outcome"]==a["outcome"]
        assert r["state"]==a["state"] and 0<=r["posts"]<=10
        total+=r["posts"]
        assert total==r["total"]
        rows.append(dict(r,category="apps",observed=a["apps"]))
    assert total==summary["posts"]
    for r in rows:
        assert r["job"]>0 and r["job"] not in seen
        seen.add(r["job"])
    return rows


def report(root):
    seen=set()
    a,b=(verify(root,side,seen) for side in ("old","new"))
    assert len(a)==len(b)==19 and len(seen)==38
    counters={}
    pairs=[]
    for x,y in zip(a,b):
        cat=x["category"]
        assert y["category"]==cat and x["case"]==y["case"]
        label=("both","lost","gained","neither")[2*(x["outcome"]!="ok")+(y["outcome"]!="ok")]
        for k in ("total",cat):
            c=counters.setdefault(k,Counter())
            c["n"]+=1
            c["old"]+=int(x["outcome"]=="ok")
            c["new"]+=int(y["outcome"]=="ok")
            c["posts_old"]+=x["posts"]
            c["posts_new"]+=y["posts"]
            c[label]+=1
        pairs.append(dict(group=cat,case=x["case"],outcomes=[x["outcome"],y["outcome"]],jobs=[x["job"],y["job"]]))
    def coverage(rows):
        return sorted(set(app for r in rows for app in r.get("observed",[])))
    return dict(summary=counters,old_apps=coverage(a),new_apps=coverage(b),pairs=pairs)


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    print(json.dumps(report(Path(sys.argv[1] if len(sys.argv)>1 else "build/chat66")),ensure_ascii=False,indent=2))
