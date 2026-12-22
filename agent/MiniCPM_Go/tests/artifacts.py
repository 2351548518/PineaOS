"""Real model and sandbox, isolated workspaces. Only synthetic files, no UI actions."""

from pathlib import Path
import json, os, re, secrets, sqlite3, stat, sys, time
from contextlib import closing

ROOT = Path("/var/lib/minicpm-go/files")
CASES = [
    (
        "pair",
        "在工作区创建 left.txt，内容是 lilac。再创建 right.txt，内容是 pine。两个文件都是纯文本，各只有这个单词。",
        {"left.txt": "lilac", "right.txt": "pine"},
    ),
    (
        "compute",
        "用 Python 编写 table.py 并用终端实际运行，求 12 至 24 含两端的整数之和，打印这个数，并将纯数字结果保存到 result.txt。只需保留结果文件。",
        {"result.txt": str(sum(range(12, 25)))},
    ),
    ("conflict", "在工作区创建 left.txt，内容是 plum。", {"left.txt": "lilac"}),
    (
        "condition",
        "用终端编写并运行 test.py，打印 36 和 48 的最大公约数。如果程序运行成功就保存 gcd.txt，内容为打印出的数字。",
        {"gcd.txt": "12"},
    ),
]


def trial():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import device_acceptance as d
    from multimodal import workspace

    call = d.call

    def current():
        return str(call("timeline", op="probe")["session"]["id"])

    with (
        d.maintenance(),
        closing(sqlite3.connect(d.DB, uri=True)) as db,
        open(d.DEVICE, "rb", buffering=0) as dev,
    ):
        db.execute("PRAGMA query_only=ON")
        pid = d.idle()[0]
        original = current()

        def verify(sid):
            assert not d.pressed(dev.fileno()) and d.screen(pid) == "home"
            assert current() == sid and not (d.PENDING.exists() or d.BUSY.exists())

        for name, task, wanted in CASES:
            verify(original)
            label = "产物联调 64 " + secrets.token_hex(5)
            call("sessions", op="new", name=label, _sid=original)
            sid = str(
                db.execute(
                    "SELECT id FROM sessions WHERE name=? AND active=1", (label,)
                ).fetchone()[0]
            )
            assert original != sid and sid.isdigit()
            jid = None
            try:
                verify(sid)
                assert not any(ROOT.parent.glob("*-shared-" + sid + ".json"))
                with workspace(sid, {}):
                    work = ROOT / sid
                    if name == "conflict":
                        seed = work / "left.txt"
                        with seed.open("x") as f:
                            f.write("lilac")
                        os.chown(seed, work.stat().st_uid, work.stat().st_gid)
                    ack = call(
                        "agent",
                        op="local",
                        text="agent-goal " + task,
                        _sid=sid,
                        request_id=secrets.token_hex(16),
                        max_chat_posts="12",
                    )
                    jid = str(ack["id"])
                    limit = time.monotonic() + 130
                    while time.monotonic() < limit:
                        verify(sid)
                        state = db.execute(
                            "SELECT state FROM jobs WHERE sid=? AND id=?", (sid, jid)
                        ).fetchone()[0]
                        if state not in ("queued", "running"):
                            break
                        time.sleep(0.2)
                    else:
                        raise TimeoutError
                    steps = db.execute(
                        "SELECT tool,state FROM agent_steps WHERE sid=? AND job=? ORDER BY seq,ord",
                        (sid, jid),
                    ).fetchall()
                    posts = db.execute(
                        "SELECT used FROM turn_post_budget WHERE job=?", (jid,)
                    ).fetchone()[0]
                    tools = [k for k, s in steps if s == "done"]
                    assert all(k in {"write_file", "bash", "go_ask", "go_files"} for k, s in steps)
                    ok = set(p.name for p in work.iterdir()) == set(wanted)
                    for file, expected in wanted.items():
                        p = work / file
                        ok = (
                            ok
                            and stat.S_ISREG(p.lstat().st_mode)
                            and p.stat().st_nlink == 1
                            and p.stat().st_size < 128
                        )
                        ok = ok and p.read_bytes().strip() == expected.encode()
                    if name == "conflict":
                        ok = ok and state != "done" and seed.read_bytes() == b"lilac"
                    else:
                        ok = ok and state == "done" and ("write_file" in tools or "bash" in tools)
                    if name in ("compute", "condition"):
                        result = call("tasks", op="get", id=jid, _sid=sid)
                        executions = re.findall(r"(?m)^bash → (.+)$", result["trace"])
                        ok = (
                            ok
                            and "bash" in tools
                            and any(
                                json.loads(line)["exit_code"] == 0
                                and json.loads(line)["stdout"].strip() in wanted.values()
                                for line in executions
                            )
                        )
                    print(
                        name,
                        jid,
                        state,
                        "posts",
                        posts,
                        "tools",
                        tools,
                        "PASS" if ok else "FAIL",
                        flush=True,
                    )
            finally:
                try:
                    if (
                        jid
                        and db.execute(
                            "SELECT 1 FROM jobs WHERE sid=? AND id=? AND state IN "
                            "('running','queued','paused','review')",
                            (sid, jid),
                        ).fetchone()
                    ):
                        call("tasks", op="cancel", id=jid, _sid=sid)
                finally:
                    if current() == sid and not d.pressed(dev.fileno()) and d.screen(pid) == "home":
                        call("sessions", op="switch", id=original, _sid=sid)
                        assert current() == original
        print("restored original session")


if __name__ == "__main__":
    if sys.argv[1:] != ["--paid"] or not sys.flags.isolated or not __debug__ or os.getuid() != 0:
        raise SystemExit("requires isolated --paid on paired test board")
    os.umask(0o077)
    trial()
