"""Run via an isolated copy of the installed service. No MAP unless explicitly selected."""

from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents_device as device


def exercise(api, agents, paid):
    from agent_loop import options

    b = agents.Board(api.call, 1)
    writer = b.create("通知起草", "根据给定事实编写通知，必须保留图书馆和周五。")
    editor = b.create("校验", "只负责核实通知中的两个关键词。")
    for aid in [writer, editor]:
        b.edit(aid, enabled=True)
    cfg = dict(options(), rounds=3, terms="图书馆 周五")
    cid = b.plan(writer, device.TASK)
    b.submit(b.preview(cid, [writer, editor], 0 if paid else 3600, auto=cfg))
    jid = b.card(cid)["jid"]
    del b
    get = lambda: api.call("tasks", op="get", id=jid)
    job = get()
    device.check_voice(api, jid, job)
    if not paid:
        b = agents.Board(api.call, 1)
        b.control(cid, "pause")
        assert get()["state"] == "paused"
        b.control(cid, "resume")
        b.stop(editor)
        assert get()["state"] == "cancelled" and not api.call("files", op="list")["files"]
        print("PASS autonomous job pause, resume, revoke and private queue. No MAP.")
        return
    until = time.monotonic() + 180
    while job["state"] in ("queued", "running") and time.monotonic() < until:
        time.sleep(0.25)
        job = get()
    device.check_voice(api, jid, job)
    assert job["state"] == "done", agents.job_summary(job)[-235:]
    name = f"agent-{jid}-1.md"
    result = api.call("files", op="read", name=name)["text"]
    assert all(key in result for key in cfg["terms"].split())
    restored = agents.Board(api.call, 1)
    restored.sync()
    receipt = restored.card(cid)
    assert receipt["state"] == "done"
    assert agents.digest(result)[:12] in receipt["info"]
    assert name in receipt["info"] and len(restored.letters(editor)) == 1
    print("PASS autonomous delivery, verified output and mailbox", receipt["info"])


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--map"]):
        raise SystemExit("use --map for paid short test")
    device.exercise = exercise
    device.run(bool(sys.argv[1:]))
