"""Supervised system-boot probe, no reboot or database mutation here.
Submit only the documented arithmetic command to the installed service.
"""

import json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_service_media as r
import activate_extensions as ext

BOOT = Path("/proc/sys/kernel/random/boot_id")
META = ROOT / "build/boot52.private"
CLI = "/opt/pineacam/minicpm-go/goctl"


def go(*args):
    return json.loads(subprocess.check_output([CLI, *args], timeout=6))


def steps(j):
    rows = sorted(go("log", j)["steps"], key=lambda x: int(x["seq"]))
    for i, row in enumerate(rows, 1):
        assert str(row["job"]) == j and int(row["seq"]) == i and int(row["ord"]) == 1
        assert row["state"] == "done"
    return rows


def prepare():
    assert not os.path.lexists(META)
    home = r.v.idle()
    r.last.disallow_pending()
    with ext.idle_guard():
        assert r.v.BOARD.read_text().strip() == home
    # The wait preserves the previous receipt without keeping a worker running.
    j = str(go("run", "计算 17*19然后等待 90然后核对 323然后计算 323+7然后核对 330")["id"])
    assert j.isdigit()
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        job = go("job", j)
        if job["state"] == "queued" and "90" in job.get("output", ""):
            break
        time.sleep(0.25)
    else:
        raise RuntimeError("did not reach wait checkpoint")
    before = steps(j)
    assert [x["tool"] for x in before] == ["code", "wait"]
    with META.open("x") as f:
        json.dump(dict(boot=BOOT.read_text(), job=j, before=before), f)
        f.flush()
        os.fsync(f.fileno())
    assert r.v.idle() == home
    with open(ext.TOUCH, "rb", buffering=0) as f:
        state = ext.home(f.fileno())
        for _ in range(12):
            time.sleep(0.08)
            ext.home(f.fileno(), state)
    assert go("job", j)["state"] == "queued"
    print(json.dumps(dict(queued=True, job=j, completed=2, wait_s=90, desktop_idle=True)))


def verify():
    mark = json.loads(r.v.secure(META).read_text())
    assert mark["boot"] != BOOT.read_text(), "boot did not change"
    j = mark["job"]
    end = time.monotonic() + 128
    while time.monotonic() < end:
        row = go("job", j)
        if row["state"] not in ("queued", "running"):
            break
        time.sleep(1.5)
    assert row["state"] == "done", row["state"]
    after = steps(j)
    assert after[:2] == mark["before"] and [s["tool"] for s in after] == [
        "code",
        "wait",
        "check",
        "code",
        "check",
    ]
    assert "5. check 330" in row["output"]
    print(
        json.dumps(
            dict(
                boot_changed=True,
                job=j,
                done=True,
                preserved=2,
                continued=3,
                answer=330,
                tools=[x["tool"] for x in after],
                unchanged_first_receipts=True,
            )
        )
    )


if __name__ == "__main__":
    if not __debug__ or os.geteuid() or sys.argv[1:] not in (["--prepare"], ["--verify"]):
        raise SystemExit("root: --prepare or --verify")
    os.umask(0o077)
    prepare() if sys.argv[1] == "--prepare" else verify()
