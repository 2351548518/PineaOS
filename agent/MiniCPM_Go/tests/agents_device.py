"""Board only. No MAP request unless --map explicitly authorizes two synthetic turns."""

from pathlib import Path
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time

ENGINE = "/opt/pineacam/minicpm-go/minicpm-go"
APP = "/maixapp/apps/minicpm_go"
PORT = 18784
MARK = "AGENT-LOCAL-TEST"
TASK = "请写一句包含图书馆和周五的短通知，不超过30字。"


def check_voice(api, jid, admin):
    for op, args in (("get", {"id": jid}), ("list", {})):
        reply = api.request("tasks", dict(op=op, **args), limited=True)
        j = (
            reply
            if op == "get"
            else next(row for row in reply["jobs"] if str(row["id"]) == str(jid))
        )
        assert j["text"] == "智能体任务" and j["output"] == "仅限本机查看", op
        assert j["text"] != admin["text"] and j["output"] != admin["output"]
    history = api.request("history", {}, limited=True)
    for secret in (MARK, TASK, '"chain"'):
        assert secret not in json.dumps(history, ensure_ascii=False), "private event leaked"


def exercise(api, agents, paid, wait=0.2):
    sid = api.call("home")["session"]["id"]
    assert str(sid) == "1"
    b = agents.Board(api.call, sid)
    first = b.create("起草员", "写简短中文通知。")
    last = b.create("校对员", "检查并直接输出上一位成员的通知，保留图书馆和周五。")
    b.edit(first, enabled=True, memory=MARK)
    b.edit(last, enabled=True)
    cid = b.plan(first, TASK)
    review = b.preview(cid, [first, last], 0 if paid else 3600)
    assert not api.call("tasks", op="list")["jobs"]
    # A voice token cannot schedule even a delayed agent job.
    try:
        api.request(
            "tasks",
            dict(
                op="add",
                kind="chat",
                agent="yes",
                model=agents.MODELS[0],
                text=agents.dump(review["data"]),
                delay=3600,
            ),
            limited=True,
        )
    except ValueError:
        pass
    else:
        raise AssertionError("voice token unexpectedly submitted an agent job")
    assert not api.call("tasks", op="list")["jobs"]
    b.submit(review)
    jid = b.card(cid)["jid"]

    def get():
        return api.call("tasks", op="get", id=jid)

    raw = get()
    assert str(raw["verify"]) == "3" and MARK in raw["text"] and TASK in raw["text"]
    check_voice(api, jid, raw)
    if not paid:
        assert raw["state"] == "queued" and int(raw["due"]) > time.time() + 3500
        b.control(cid, "pause")
        assert b.card(cid)["state"] == "paused"
        b.control(cid, "resume")
        assert b.card(cid)["state"] == "queued"
        b.stop(first)
        assert get()["state"] == "cancelled" and not b.letters(last)
        print(
            "PASS delayed queue, voice denial and redaction, pause, resume, stop. No MAP request."
        )
        return
    deadline = time.monotonic() + 105
    while raw["state"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(wait)
        raw = get()
    check_voice(api, jid, raw)
    if raw["state"] != "done":
        raise AssertionError("relay status: " + raw["state"] + " " + agents.job_summary(raw)[-150:])
    restored = agents.Board(api.call, sid)
    restored.sync()
    restored.sync()
    results = restored.card(cid)["parts"]
    assert len(results) == 2 and all(p["reply"].strip() for p in results)
    assert len(restored.letters(last)) == 1
    assert restored.letters(last)[0]["body"] == results[0]["reply"]
    follow = restored.plan(last, "继续上次的修改")
    snapshot = restored.preview(follow, [last])["data"]["chain"][0]
    assert (
        len(snapshot["history"]) == 1
        and snapshot["history"][0][1] == results[-1]["reply"][:650].strip()
    )
    assert not snapshot["memory"]
    assert len(api.call("tasks", op="list")["jobs"]) == 1
    print("PASS two-step synthetic relay, inbox, follow-up context, voice denial and redaction.")
    print("final answer:", results[-1]["reply"][:100])


def run(paid):
    import pwd

    sys.path.insert(0, APP)
    import agents, harness

    account = pwd.getpwnam("minicpm-go")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as lab, tempfile.TemporaryDirectory() as state:
        agents.STATE = harness.DATA = Path(state)
        harness.PORT = PORT
        for role in ("admin", "voice"):
            token = secrets.token_hex(32)
            (harness.DATA / (role + ".token")).write_text(token)
            f = Path(lab) / (role + ".token")
            f.write_text(token)
            os.chown(f, account.pw_uid, account.pw_gid)
        key = Path(lab) / "map.key"
        if paid:
            key.symlink_to("/var/lib/minicpm-go/map.key")
        else:
            key.write_text("placeholder-for-delayed-queue-only")
            os.chown(key, account.pw_uid, account.pw_gid)
        os.chown(lab, account.pw_uid, account.pw_gid)
        proc = subprocess.Popen(
            [ENGINE, str(PORT)],
            cwd=lab,
            user=account.pw_uid,
            group=account.pw_gid,
            extra_groups=[],
            start_new_session=True,
        )
        try:
            for _ in range(40):
                if proc.poll() is not None:
                    raise RuntimeError("isolated service startup failed")
                time.sleep(0.08)
                try:
                    harness.call("home")
                except OSError:
                    continue
                break
            else:
                raise TimeoutError("isolated service unavailable")
            exercise(harness, agents, paid)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    import signal

                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--map"]):
        raise SystemExit("usage: python3 -I -B agents_device.py [--map]")
    run(bool(sys.argv[1:]))
