"""Stage in mgo/build/chat64 beside a verified chat63. No live databases or keys."""

from pathlib import Path
import fcntl
import io
import json
import os
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "chat63"))
import release_chat as prev

v = prev.v
app = prev.r.A
agent = prev.r.B / "go-agent"
py = ["harness", "protocol", "live", "headless54", "sequence", "schema"]
ext = [k + ".cpython-313-aarch64-linux-gnu.so" for k in py[:3]]
files = {
    agent: ROOT / "build/worker53",
    **{app / k: ROOT / k for k in [x + ".py" for x in py] + ext},
}
backup = ROOT / "before64.zip"
pin = backup.with_suffix(".sha256")


def current():
    return {p: prev.read(p) for p in files}


def validate():
    v.secure(ROOT)
    blobs = {}
    manifest = json.loads(v.secure(ROOT / "manifest.json").read_bytes())
    assert {i["file"] for i in manifest} == set(ext)
    for p, staged in files.items():
        raw = v.secure(staged).read_bytes()
        if p.suffix == ".py":
            compile(raw, p.name, "exec")
        else:
            assert raw == v.executable(staged)
        assert 0 < len(raw) < 8_000_000
        blobs[p] = raw
    for i in manifest:
        assert v.sha(blobs[app / i["file"]]) == i["sha256"]
        assert v.sha(blobs[app / (i["name"] + ".py")]) == i["source_sha256"]
    return blobs


def save():
    assert not os.path.lexists(backup) and not os.path.lexists(pin)
    orig = current()
    assert all(orig.values())
    plan = {"before": prev.hashes(orig), "after": prev.hashes(validate())}
    plan["trial"] = dict(plan["before"])
    plan["trial"][str(agent)] = plan["after"][str(agent)]
    assert len(set(x[str(agent)] for x in (plan["before"], plan["after"]))) == 2
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for p, raw in orig.items():
            z.writestr(str(p.relative_to("/")), raw)
        z.writestr("plan.json", json.dumps(plan, sort_keys=True))
    v.atomic(backup, data.getvalue(), 0o600)
    v.atomic(pin, v.sha(data.getvalue()).encode(), 0o600)
    print("backup SHA256", v.sha(data.getvalue()))


def load():
    data = v.secure(backup).read_bytes()
    assert v.sha(data) == v.secure(pin).read_text().strip()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        orig = {p: z.read(str(p.relative_to("/"))) for p in files}
        plan = json.loads(z.read("plan.json"))
    assert prev.hashes(orig) == plan["before"]
    return plan, orig


def check_services():
    for unit in (v.UNIT, "pineadesk.service", "pinea-network.service"):
        assert v.system("is-active", unit) == "active"
    assert (Path("/proc") / v.BOARD.read_text().split()[0] / "exe").samefile(prev.r.FRONT)


def status(plan):
    now = prev.hashes(current())
    target = next((k for k in plan if plan[k] == now), None)
    assert target, "Mixed or unexpected installation"
    check_services()
    print(target, len(files), "verified", now[str(agent)])
    return target


def switch(target):
    plan, orig = load()
    dest = dict(orig)
    if target != "before":
        staged = validate()
        assert prev.hashes(staged) == plan["after"]
        dest = staged if target == "after" else {**orig, agent: staged[agent]}
    assert prev.hashes(dest) == plan[target]
    start = current()
    before = prev.hashes(start)
    if before == plan[target]:
        return status(plan)
    for k, value in before.items():
        assert value in (plan["before"][k], plan["after"][k])
    if target != "before":
        assert before == plan["before"] or before == plan["trial"]
    with prev.maintenance():
        home = v.idle()
        prev.old.quiet(home)
        prev.r.last.disallow_pending()
        check_services()
        try:
            for p, raw in dest.items():
                if raw == start[p]:
                    continue

                def guard():
                    prev.old.quiet(home)
                    assert prev.read(p) == start[p]

                v.atomic(p, raw, prev.mode(p), guard)
            assert status(plan) == target
        except BaseException:
            for p in reversed(files):
                if start[p] != dest[p] and prev.read(p) == dest[p]:
                    v.atomic(p, start[p], prev.mode(p))
            assert prev.hashes(current()) == before
            raise


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    v.secure(ROOT)
    with (prev.HERE / "install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "backup":
            save()
            assert status(load()[0]) == "before"
        elif cmd == "verify":
            status(load()[0])
        elif cmd in ("trial", "install", "restore"):
            switch({"trial": "trial", "install": "after", "restore": "before"}[cmd])
        else:
            raise SystemExit("backup, verify, trial, install or restore")
