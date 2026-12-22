"""Integration probe using a temporary service, synthetic numbers and a bounded plan."""

import time, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents_device as test


def exercise(api, agents, paid):
    from agent_loop import options
    import node_plugins

    spec = node_plugins.decode(
        (Path(__file__).resolve().parents[1] / "examples/measure.node.json").read_text("utf8")
    )
    r = node_plugins.run(spec, dict(kind="tool", id="measure", text="12#16#20"))
    assert "16.00" in r["result"]
    api.call("files", op="create", name="sample.md", text=r["result"])
    print("Node -> sample.md, three synthetic samples, average verified", flush=True)
    b = agents.Board(api.call, 1)
    a = b.create("报告员", "根据材料撰写中文质检简报，数字必须原样保留。")
    e = b.create("审核员", "审核简报，检查样本数与平均值是否与材料一致。")
    for k in a, e:
        b.edit(k, enabled=True)
    cfg = dict(
        options(),
        source="sample.md",
        rounds=3,
        schedule=1,
        terms="样本数=3 最小值=12 最大值=20 平均值=16.00",
    )
    cid = b.plan(
        a,
        "出一份质检简报，逐行列出样本数、最小值、最大值、平均值，每项遵循字段=数值。不要添加其他数字。",
    )
    b.submit(b.preview(cid, [a, e], 0, auto=cfg))
    jid = b.card(cid)["jid"]
    del b
    start = time.monotonic()
    prev = ""
    while time.monotonic() - start < 320:
        job = api.call("tasks", op="get", id=jid)
        if job["state"] != prev:
            prev = job["state"]
            print("time", round(time.monotonic() - start, 2), prev, flush=True)
        if prev not in ("queued", "running"):
            break
        time.sleep(0.4)
    test.check_voice(api, jid, job)
    assert prev == "done", agents.job_summary(job)[-330:]
    b = agents.Board(api.call, 1)
    b.sync()
    card = b.card(cid)
    assert card["state"] == "done"
    for n in (1, 2, 3):
        name = f"agent-{jid}-{n}.md"
        body = api.call("files", op="read", name=name)["text"]
        print(name, body[:150].strip())
        assert all(w in body for w in ("12", "20", "16.00", "3"))
        assert agents.digest(body)[:12] in card["info"]
    assert time.monotonic() - start >= 115
    print("PASS three autonomous deliveries", card["info"])


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--map"]:
        raise SystemExit("Use --map for a maximum of nine text calls")
    test.exercise = exercise
    test.run(True)
