"""Approved paired-board acceptance, never invoked during startup or offline tests.
The quota includes retries after HTTP errors. TCP retries send zero HTTP bytes.
"""

import os, sys, sqlite3, time, re, json, fcntl
from pathlib import Path
from contextlib import closing

HERE = Path(__file__).resolve().parents[1]
DESK = HERE.parents[3]
sys.path[:0] = [
    "/maixapp/apps/minicpm_go",
    "/maixapp/apps/pinea_desk",
    str(DESK / "tests"),
    str(DESK / "tools"),
    "/opt/pineacam/apps16/sdk",
    "/opt/pineacam/apps16/camera",
]
from session import verified, sdk_ready
from registry import list_apps
from verify_buddy import maintenance
from activate import idle, STATE
from device import only, state, lamp, counts, remaining, call, BUSY, PENDING
from gestures import DEVICE, path_for, dispatch, verify, pressed
import harness

DB = "file:/var/lib/minicpm-go/go.db?mode=ro"
GO = "active minicpm_go"
CAM = "active camera"
ALBUM = "system photos"
UP = (299, 473, 300, 290)
CASES = {
    "hello": ("你好", 2, GO),
    "preview": ("打开相机", 4, CAM),
    "shoot": ("打开相机拍照", 6, GO),
    "gallery": ("打开相机拍一张照片，然后打开相册查看这张照片", 8, ALBUM),
    "explain": ("如何拍照？只解释，不打开相机", 2, GO),
}


def log(*args):
    print(*args, flush=True)


def screen(pid):
    s = state()
    assert s.startswith(str(pid) + " ") and lamp() > 0 and counts() > 0, "display changed"
    return s.split(" ", 1)[1]


def render(name, fd, pid, deadline=6):
    t = time.monotonic() + deadline
    while time.monotonic() < t:
        assert not pressed(fd), "user active"
        if screen(pid) == name:
            return
        time.sleep(0.05)
    raise RuntimeError("Expected " + name + ", observed " + screen(pid))


def tap(coords, expected, fd, token):
    assert only("pinea_desk") == token and not pressed(fd)
    assert not (BUSY.exists() or PENDING.exists() or remaining())
    check = lambda: screen(token[0]) == expected
    assert check()
    dispatch(fd, path_for(coords), 0.14 if len(coords) == 2 else 0.34, check, lambda: None)
    time.sleep(0.36)
    assert not pressed(fd), "user active"


def usage(db):
    return db.execute(
        "SELECT coalesce(sum(b.used),0) FROM turn_post_budget b JOIN jobs j ON j.id=b.job "
        "JOIN sessions s ON s.id=j.sid WHERE s.name='交互验证 63'"
    ).fetchone()[0]


def verify_shot(token):
    import sdk_sequence

    receipt, result = sdk_sequence.verify_photo(token)
    assert result == dict(photo=token, saved=True, indexed=True)
    path = sdk_sequence.PICTURES / receipt['path']
    assert path.stat().st_size > 1024
    log(
        "new file", receipt["path"], path.stat().st_size, "bytes, JPEG decode + Rust album index OK"
    )


def run(name, fd, token, sid, db, card=False):
    pid = token[0]
    text, cap, dest = CASES[name]
    assert usage(db) + cap <= 30
    assert screen(pid) == GO and not pressed(fd)
    assert str(call("timeline", op="probe")["session"]["id"]) == sid
    assert harness.execution_mode(sid) == "full"
    assert not any(j["state"] in ("running", "queued") for j in call("background")["jobs"])
    rid = os.urandom(16).hex()
    body = dict(
        op="local", _sid=sid, text="agent-goal " + text, request_id=rid, max_chat_posts=str(cap)
    )
    start = time.monotonic()
    result = call("agent", **body)
    jid = result['id']
    assert result["request_id"] == rid
    assert call("agent", **body)["id"] == jid
    assert call("agent", op="lookup", _sid=sid, request_id=rid)["id"] == jid
    log("start", name, jid, "duplicate ACK resolved")
    visited = []
    while time.monotonic() - start < 105:
        assert not pressed(fd), "physical input"
        current = screen(pid)
        if not visited or visited[-1] != current:
            visited.append(current)
            log(" +", round(time.monotonic() - start, 2), current)
        if current not in (
            "home",
            "loading minicpm_go",
            "loading photos",
            "loading camera",
            "paused minicpm_go",
            "returning",
            "handoff",
            GO,
            ALBUM,
            CAM,
        ):
            raise RuntimeError("Unexpected foreground " + current)
        row = db.execute("SELECT state FROM jobs WHERE id=? AND sid=?", (jid, sid)).fetchone()
        if row[0] not in ("queued", "running"):
            break
        time.sleep(0.075)
    else:
        raise RuntimeError("job pending")
    time.sleep(0.65)
    j = call("tasks", op="get", id=jid, _sid=sid)
    trace = j.get("trace", "")
    tools = db.execute(
        "SELECT tool,state FROM agent_steps WHERE job=? ORDER BY seq,ord", (jid,)
    ).fetchall()
    log(
        "end",
        j["state"],
        round(time.monotonic() - start, 2),
        "s",
        tools,
        "total chat posts",
        usage(db),
    )
    for detail in trace.splitlines():
        if re.fullmatch(
            r'MAP [0-9]+\.[0-9]+ (?:-|v[46])(?: new)? dns=\d+ tcp=\d+ tls=\d+ first=\d+ ms http=\d+ curl=\d+',
            detail,
        ):
            log(detail)
    assert usage(db) <= 30
    view = call("timeline", turns="yes", _sid=sid, summary="yes")
    ev = [e for e in view["events"] if str(e.get("job_id")) == str(jid)]
    assert [e["kind"] for e in ev] == [("assistant" if j["state"] == "done" else "error"), "user"]
    assert ev[-1]["text"] == text and ev[0]["text"] == j["output"][:1600]
    assert all("调度模型 " not in e["text"] for e in ev)
    if j["state"] != "done":
        log("failure", j["output"][:120], j.get("action"))
        for step in trace.splitlines():
            if " × " in step:
                log(step[:100])
        return False
    assert screen(pid) == dest
    if name in ("hello", "explain"):
        assert not tools and set(visited) == {GO}
    if dest == CAM:
        assert (
            CAM in visited and not j.get("photo") and not any(t == "take_photo" for t, _ in tools)
        )
    if name in ("shoot", "gallery"):
        assert (
            j.get("action") == "photo"
            and CAM in visited
            and sum(t == "take_photo" for t, _ in tools) == 1
        )
        verify_shot(j["photo"])
        if dest == ALBUM:
            assert ALBUM in visited and ("open_photo", "done") in tools
        if card:
            assert dest == GO and view["jobs"][0]["id"] == jid
            # Verify that the chat card opens exactly this receipt. No fallback to another photo.
            check = call("agent", op="photo-check", id=jid, _sid=sid)
            log("read-only check", check.get("action"))
            assert check.get("photo") == j["photo"] and check.get("action") == "photo"
            time.sleep(0.65)
            tap((255, 339), GO, fd, token)
            render(ALBUM, fd, pid)
            log("photo card handoff OK")
    return True


def main(name):
    assert __debug__ and os.getuid() == 0 and name in CASES
    assert [a["id"] for a in list_apps()][:1] == ["minicpm_go"]
    assert verified("minicpm_go") and all(sdk_ready(k) for k in ("camera", "photos"))
    with (
        maintenance(),
        open(DEVICE, "r+b", buffering=0) as screenfile,
        closing(sqlite3.connect(DB, uri=True)) as db,
    ):
        fd = screenfile.fileno()
        verify(fd)
        token = idle()
        pid = token[0]
        assert usage(db) + CASES[name][1] <= 30
        original = str(call("timeline", op="probe")["session"]["id"])
        name63 = "交互验证 63"
        match = db.execute(
            "SELECT id FROM sessions WHERE name=? ORDER BY id DESC LIMIT 1", (name63,)
        ).fetchone()
        if match:
            assert (HERE / "qa.sid").read_text().strip() == str(match[0])
            call("sessions", op="switch", id=str(match[0]), _sid=original)
        else:
            call("sessions", op="new", name=name63, _sid=original)
        sid = str(call("timeline", op="probe")["session"]["id"])
        if not match:
            (HERE / "qa.sid").write_text(sid)
        try:
            tap(UP, "home", fd, token)
            assert (STATE / "qa-page").read_text().strip() == str(pid) + " 0"
            tap((89, 188), "home", fd, token)
            render(GO, fd, pid)
            time.sleep(1)
            passed = run(name, fd, token, sid, db, name == "shoot")
            time.sleep(0.5)
            final = screen(pid)
            assert final in (CAM, GO, ALBUM)
            tap(UP, final, fd, token)
            time.sleep(0.66)
            if screen(pid) == "paused minicpm_go":
                assert (STATE / "qa-page").read_text().strip() == str(pid) + " 0"
                tap((89, 188), "paused minicpm_go", fd, token)
                render(GO, fd, pid)
                time.sleep(0.6)
                tap(UP, GO, fd, token)
            render("home", fd, pid)
            assert passed
        finally:
            if (
                screen(pid) == "home"
                and not pressed(fd)
                and not db.execute(
                    "SELECT 1 FROM jobs WHERE sid=? AND state IN ('queued','running')", (sid,)
                ).fetchone()
            ):
                call("sessions", op="switch", id=original, _sid=sid)
                log("restored previous session")
    log("PASS", name)


if __name__ == "__main__":
    main(sys.argv[1])
