"""Reply once to the original D item that requested an app name. No new goal.
Keep the frozen ABCDE audit unchanged. Output only status and public receipts.
"""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pairs
import board_business as runner
import audit_business

d = runner.d


def run(b, db, fd):
    b.verify(fd)
    token = b.idle()
    pid = token[0]
    assert not b.pressed(fd) and d.quiet(db)
    orig = d.current(b)
    frozen = json.loads((HERE.parent / "audit67-ABCDE.json").read_text())
    (row,) = [
        r
        for r in frozen["records"]
        if r["suite"] == "pairs67" and r["case"] == 9 and r["cohort"] == "D"
    ]
    job = row["job"]
    prior, record = audit_business.read(db, job, "独立验收 64 pairs67-D")
    sid = str(prior[0])
    assert sid != orig and prior[-1] == "独立验收 64 pairs67-D"
    assert prior[4] == "agent-goal " + pairs.CASES[8].prompt
    assert row["digest"] == record["digest"] and record["state"] == row["state"] == "paused"
    assert (
        row["foreground"] == ["yolo11_seg"]
        and row["released"]
        and row["vin_delta"]["yolo11_seg"] > 0
    )
    assert row["steps"][-1] == ["go_ask", "review"]
    assert db.execute(
        "select question from agent_resume where sid=? and job=? and answer=''", (sid, job)
    ).fetchone() == ("目标检测应用名称是什么？",)
    assert b.verified("minicpm_go") and all(
        b.verified(a) and b.sdk_ready(a) for a in ("yolo11_seg", "yoloworld")
    )
    case = pairs.CASES[8]
    seen = []
    samples = []
    start = time.monotonic()
    try:
        b.call("sessions", op="switch", id=sid, _sid=orig)
        b.tap(b.UP, "home", fd, token)
        assert (b.STATE / "qa-page").read_text().strip() == str(pid) + " 0"
        b.tap((89, 188), "home", fd, token)
        b.render(b.GO, fd, pid)
        time.sleep(0.8)
        assert d.current(b) == sid and b.screen(pid) == b.GO and not b.pressed(fd) and d.quiet(db)
        key = d.request_key("pairs67-D", 9, True)
        assert d.submit(b, sid, key, op="reply", id=str(job), text="目标检测指 YOLO-World。") == job
        while time.monotonic() - start < 160:
            assert not b.pressed(fd)
            screen = b.screen(pid)
            allowed = {
                "home",
                "handoff",
                "returning",
                "paused minicpm_go",
                "loading minicpm_go",
                b.GO,
            }
            assert screen in allowed or screen in [
                s + a for a in case.apps for s in ("loading ", "active ")
            ]
            if screen.startswith("active ") and screen != b.GO:
                app = screen.split(" ")[1]
                if not seen or seen[-1] != app:
                    seen.append(app)
                if app == "yoloworld":
                    count = runner.vin()
                    if count is not None:
                        samples.append(count)
            state = db.execute(
                "select state from jobs where id=? and sid=?", (job, sid)
            ).fetchone()[0]
            if state not in ("running", "queued"):
                break
            time.sleep(0.06)
        time.sleep(0.8)
        assert d.quiet(db) and d.current(b) == sid and not b.pressed(fd)
        after, obs = audit_business.read(db, job, "独立验收 64 pairs67-D")
        obs.update(
            foreground=seen,
            vin_delta=(max(samples) - min(samples) if samples else 0),
            released=runner.vin() is None,
            returned=b.screen(pid) == b.GO,
            answer_ok=after[2].strip("。 ") == "实例分割、目标检测",
            initial_digest=row["digest"],
        )
        obs["same_task_reply"] = bool(
            db.execute(
                "select 1 from turn_answers where job=? and sid=? and request_id=?", (job, sid, key)
            ).fetchone()
        )
        with (HERE.parent / "recovery67.json").open("x") as f:
            json.dump(obs, f, ensure_ascii=False, indent=2)
        print(
            "recovery",
            job,
            obs["state"],
            seen,
            obs["released"],
            obs["returned"],
            obs["answer_ok"],
            obs["same_task_reply"],
            flush=True,
        )
        if obs["state"] == "paused":
            b.call("tasks", op="cancel", _sid=sid, id=str(job))
    finally:
        if not b.pressed(fd) and d.quiet(db) and d.current(b) == sid:
            if b.screen(pid) == "paused minicpm_go":
                assert (b.STATE / "qa-page").read_text().strip() == str(pid) + " 0"
                b.tap((89, 188), "paused minicpm_go", fd, token)
                b.render(b.GO, fd, pid)
                time.sleep(0.65)
            if b.screen(pid) == b.GO:
                b.tap(b.UP, b.GO, fd, token)
                b.render("home", fd, pid)
            if b.screen(pid) == "home" and not b.pressed(fd):
                b.call("sessions", op="switch", id=orig, _sid=sid)
        assert d.current(b) == orig


if __name__ == "__main__":
    if not __debug__ or not sys.flags.isolated or sys.argv[1:] != ["--paid", "--local-camera"]:
        raise SystemExit("Requires -IB --paid --local-camera")
    import device_acceptance

    os.umask(0o077)
    assert not (HERE.parent / "recovery67.json").exists()
    with (
        device_acceptance.maintenance(),
        open(device_acceptance.DEVICE, "r+b", buffering=0) as f,
        closing(sqlite3.connect(device_acceptance.DB, uri=True)) as db,
    ):
        run(device_acceptance, db, f.fileno())
