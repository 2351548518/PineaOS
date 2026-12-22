"""Opt-in synthetic MAP tool smoke test. No microphone, real files, screen or display."""

import os, sqlite3, sys, subprocess, time, json, fcntl, contextlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from qa_local import SCHEMA

CASES = {
    "guard": (
        "请调用 go_files 创建 check.txt，写入 GREEN。再用 go_files 重新读取 check.txt，原样报告正文。不许猜测输入，也不要跳过读回。",
        "go_files",
        "GREEN",
    ),
    "pipeline": (
        "执行这组相互依赖的工作。先用 go_files 读取 rules.txt，找到倍数。再用 go_exec 实际执行 grep ERROR events.log | wc -l，取得错误行数。接着用 go_code 计算错误行数乘以倍数加 7。调用 go_files 创建 score.txt，只写计算结果。然后向 score.txt 追加新的一行 VERIFIED。最后重新读取 score.txt 确认并原样回复两行。",
        "go_code",
        "VERIFIED",
    ),
    "math": (
        "请调用 go_code，用代码 print(sum) 的等价算式计算 23 乘以 47 加 9。仅输出最终数字。",
        "go_code",
        "1090",
    ),
    "files": (
        "请实际调用 go_files 创建 note.txt，正文为 orange。然后追加第二行 kiwi。重新读取文件确认两行，最后只回复两行文本。",
        "go_files",
        "kiwi",
    ),
    "log": (
        "调用 go_exec 跑这个命令 tail -n 5 demo.log | grep ERROR | wc -l，告诉我 ERROR 有几行，只回复数字。",
        "go_exec",
        "2",
    ),
    "ask": (
        "先调用 go_ask 问我选哪种颜色，等我回答后再调用 go_files 创建 color.txt，内容为我回答的英文颜色。完成后报告颜色。",
        "go_ask",
        "blue",
    ),
    "scenario": (
        "你是离线模拟页面检查员。合成页面 mock.txt 第二行有状态号。请调用 go_files 读取 mock.txt，再调用 go_code 计算状态号乘以3，最后调用 go_files 创建 result.txt，只写入计算出的数字。",
        "go_files",
        "51",
    ),
}


def test(name):
    if name not in CASES or os.geteuid() == 0 or Path.cwd().resolve() != HERE / "synthetic":
        raise SystemExit(2)
    user, expected, word = CASES[name]
    quota = Path(".calls")
    if quota.stat().st_size >= 29:
        raise SystemExit("Reached budget")
    assert not (Path("go.db").exists() and Path("go.db").is_symlink())
    with contextlib.closing(sqlite3.connect("go.db", isolation_level=None)) as db:
        if not db.execute("select name from sqlite_master where name='sessions'").fetchone():
            db.executescript(SCHEMA)
        row = db.execute(
            "INSERT INTO jobs(sid,kind,text,model,state,due,period,ts,verify) VALUES(1,'chat',?,'MiniCPM5-2B','running',0,0,0,5)",
            (user,),
        )
        jid = row.lastrowid
        sid = jid + 10
        db.execute("update jobs set sid=? where id=?", (sid, jid))
        db.execute("INSERT INTO agent_resume(job,sid) values(?,?)", (jid, sid))
        directory = Path("files") / str(sid)
        directory.mkdir(mode=0o700, parents=True)
        if name == "log":
            (directory / "demo.log").write_text("INFO OK\nERROR red\nINFO ok\nERROR blue\nEND\n")
        if name == "scenario":
            (directory / "mock.txt").write_text("test window\n状态号 17\n")
        if name == "pipeline":
            (directory / "rules.txt").write_text("倍数 17\n", encoding="utf8")
            (directory / "events.log").write_text(
                "OK\nERROR 1\nOK\nERROR 2\nERROR 3\nOK\nERROR 4\n"
            )
        start = time.monotonic()
        paused = False
        for turn in range(2):
            with open("/var/lib/minicpm-go/map.key", "rb", buffering=0) as key:
                proc = subprocess.run(
                    [str(HERE / "go-agent-test"), str(jid)],
                    pass_fds=(3, key.fileno()),
                    preexec_fn=lambda: os.dup2(key.fileno(), 3),
                    timeout=96,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            state, output = db.execute(
                "select state,output from jobs where id=?", (jid,)
            ).fetchone()
            if state != "paused" or name != "ask" or turn:
                break
            paused = True
            db.execute("update agent_resume set answer='blue' where job=?", (jid,))
            db.execute("update jobs set state='running' where id=?", (jid,))
        tools = [
            list(r)
            for r in db.execute(
                "select tool,state from agent_steps where job=? order by seq,ord", (jid,)
            )
        ]
        ok = state == "done" and [expected, "done"] in tools and word in output
        if name in ("files", "scenario", "ask"):
            file, content = {
                "files": ("note.txt", "orange\nkiwi"),
                "ask": ("color.txt", "blue"),
                "scenario": ("result.txt", "51"),
            }[name]
            p = directory / file
            ok = ok and p.is_file() and p.read_text().strip() == content
            if name == "files":
                ok = ok and tools.count(["go_files", "done"]) >= 3
            if name == "ask":
                ok = state == "done" and paused and p.exists() and p.read_text().strip() == "blue"
            if name == "scenario":
                ok = ok and ["go_code", "done"] in tools
        if name == "pipeline":
            p = directory / "score.txt"
            ok = ok and p.is_file() and p.read_text().strip() == "75\nVERIFIED" and "75" in output
            ok = ok and tools.count(["go_files", "done"]) >= 4 and ["go_exec", "done"] in tools
        if name == "guard":
            p = directory / "check.txt"
            ok = (
                ok
                and p.is_file()
                and p.read_text().strip() == "GREEN"
                and tools.count(["go_files", "done"]) >= 2
            )
        print(
            json.dumps(
                dict(
                    case=name,
                    state=state,
                    passed=ok,
                    tools=tools,
                    elapsed=round(time.monotonic() - start, 2),
                    requests=quota.stat().st_size,
                    brief=output[:110] if not ok else "",
                ),
                ensure_ascii=False,
            ),
            flush=True,
        )


if __name__ == "__main__":
    assert __debug__ and len(sys.argv) == 2
    os.umask(0o077)
    with open(".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with open(".calls", "ab"):
            pass
        test(sys.argv[1])
