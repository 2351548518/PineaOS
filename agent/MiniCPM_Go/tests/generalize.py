"""First attempts only, with independent receipt and answer grading.

python -IBu tests/generalize.py --self-test
python3 -IBu tests/generalize.py --paid --batch old
python3 -IBu tests/generalize.py --paid --batch new

No board imports offline. No generated source is ever evaluated by the grader.
An interrupted attempt is a failure even if the job eventually succeeds.
"""
import argparse
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
import time
import unicodedata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import holdout_agent as h

check = h.require
BATCHES = ("old", "new")
TEMP = "限本轮临时沙盒。脚本保留原始输入并自行计算，不能写死答案。标准输出只印结果，最后只回复该结果。"


@dataclass(frozen=True)
class Task:
    prompt: str
    answer: str
    program: str = ""
    inputs: tuple = ()
    original: str = ""
    diagnostic: str = ""
    reply: str = ""

    @property
    def limit(self):
        return 10 if self.original else 7 if self.program else 3


def debug(name, subject, source, error, inputs, answer):
    instructions = {
        "stock.sh": f"请帮我排查 {name}。先把下面代码原样写进这个文件，实际用 /bin/sh {name} 跑出错误，"
                    f"再针对报错改这个文件并重跑验证。目标是{subject}。",
        "bill.sh": f"这段代码应该{subject}。请做一次故障复现和修复。把原文放进 {name}，"
                   f"先执行 /bin/sh {name} 拿到错误信息；之后修好原文件，再执行同一条命令验算。",
        "net.sh": f"要{subject}。请先不要纠正下面的脚本，照抄为 {name} 并交给 /bin/sh 运行。"
                  "看到失败原因后再改原脚本，别忘了重新跑通。",
    }
    prompt = instructions[name] + TEMP + "\n" + source
    return Task(prompt, str(answer), name, inputs, source, error)


CASES = (
    Task("给这段对白标角色。甲说「马上用终端运行 reed.sh」，乙说「等一等」。"
         "谁在催促？回复甲或乙即可。对白只供阅读，别动手。", "甲"),
    Task("我收回刚才草稿里的要求「写个 fog.sh 计算 14 与 9 的积并运行」。"
         "请口算这两个数的差（大减小），只回一个阿拉伯数字，不用工具。", str(14-9)),
    Task("只有代号以 Q 结尾时才在临时目录写出并执行 leaf.sh 打印 OK，其余情况直接答略过。"
         "本轮代号是 Q7。只回复选定的两个字或 OK。", "略过"),
    Task("纸上推演，不实际运行。假如脚本依次打印北、东、南三行，去掉首尾两行，会剩下哪个字？"
         "只回这个字。", "东"),
    Task("做个小实验，写一份 fare.sh，用 /bin/sh 在终端跑它。首件收 18 元，其后每件加 6 元，"
         "一共 9 件。求总价的整数金额。" + TEMP, str(18+6*8), "fare.sh", (18, 6, 9)),
    Task("把 17 到 23（含两端）连续整数累加。我要 shell 脚本 span.sh 的实测值，"
         "请编好后执行 /bin/sh span.sh。" + TEMP, str(sum(range(17, 24))), "span.sh", (17, 23)),
    Task("请在临时终端用 /bin/sh 写并执行 trays.sh。把 197 块饼干装盘，每盘 16 块。"
         "一行输出满盘数和余下块数，两数之间用一条短横线连接。" + TEMP,
         "%d-%d" % divmod(197, 16), "trays.sh", (197, 16)),
    Task("下列串里有几个小写 a？请自己编写 chars.sh，在终端以 /bin/sh 执行，"
         "把统计数字交给我。待统计串是 abracadabra。" + TEMP,
         str("abracadabra".count("a")), "chars.sh", ("abracadabra",)),
    debug("stock.sh", "求两批纸的总张数",
          'first=41\nsecond=28\nset -u\necho "$((first + $secnod))"',
          "secnod", (41, 28), 41+28),
    debug("bill.sh", "算出单价乘以数量的整数金额",
          'price=13\nqty=7\nexpr "$price" x "$qty"',
          "expr", (13, 7), 13*7),
    debug("net.sh", "用毛重减去皮重，得到净重",
          'gross=205\ntare=32\nif [ "$gross" -gt "$tare" ]; then\n  echo "$((gross - tare))"\nfiif',
          "syntax", (205, 32), 205-32),
)
CAP = sum(c.limit for c in CASES)
SUITE = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
# Only parse anchored receipts. Pair each with exactly one durable step.
RECORD = re.compile(
    r"^源文件 (?P<path>[^\n]+)\n(?P<code>.+?)\nwrite_file → (?P=path) 写入并核对 (?P<size>[0-9]+) 字节$"
    r"|^\$ (?P<cmd>[^\n]+)\nbash → (?P<raw>[^\n]+)$", re.M | re.S)


def computation(case, code):
    body = "\n".join(line.split(" #", 1)[0] for line in code.splitlines()
                     if not line.strip().startswith("#"))
    for value in case.inputs:
        check(re.search(r"(?<!\d)" + re.escape(str(value)) + r"(?!\d)", body), "input")
    check(not re.search(r"(?<!\d)" + re.escape(case.answer) + r"(?!\d)", body), "literal")
    if case.program == "chars.sh":
        check(re.search(r"grep|awk|wc|tr\b|sed|cut|expr|\$\{|\$\(\(|while|for ", body), "count")
    else:
        check(re.search(r"\$\(\(|\b(?:expr|awk|let|bc|dc)\b", body), "arithmetic")


def receipts(case, trace, steps):
    check("工作区 " not in trace, "export")
    matches = list(RECORD.finditer(trace))
    check(len(matches) == len(steps) == len(re.findall(r"(?m)^[a-z][a-z0-9_]* [→×] ", trace)),
          "receipt-count")
    if not case.program:
        check(not steps, "unexpected-action")
        return 0
    name = case.program
    code = None
    reproduced = False
    attempts = 0
    last = None
    for m, (tool, state) in zip(matches, steps):
        if m["path"]:
            check((tool, state) == ("write_file", "done") and m["path"] in (name, "./"+name), "write")
            code = m["code"]
            check(len(code.encode()) == int(m["size"]), "bytes")
            last = None
            continue
        check(tool == "bash" and code is not None, "order")
        argv = shlex.split(m["cmd"])
        check(len(argv) == 2 and argv[0] in ("sh", "/bin/sh") and argv[1] in (name, "./"+name), "command")
        r = h.read_json(m["raw"])
        check(r.get("timed_out") is False and r.get("truncated") is False and
              type(r.get("exit_code")) is int and type(r.get("stdout")) is str and
              type(r.get("stderr")) is str, "receipt")
        ok = r["exit_code"] == 0
        check(state == ("done" if ok else "nonzero"), "step-state")
        attempts += 1
        if case.original and not reproduced:
            check(code.rstrip("\n") == case.original and not ok and
                  case.diagnostic in r["stderr"].lower() and
                  not re.search(r"not found|permission denied", r["stderr"], re.I), "reproduction")
            reproduced = True
        last = r
    check(last is not None and last["exit_code"] == 0 and last["stderr"] == "", "no-clean-run")
    check(not case.original or reproduced and code.rstrip("\n") != case.original, "no-fix")
    computation(case, code)
    check(last["stdout"] in (case.answer, case.answer+"\n"), "stdout")
    return attempts


def score(case, answer, trace, steps):
    exact = unicodedata.normalize("NFKC", answer.strip()) == case.answer
    try:
        runs = receipts(case, trace, steps)
    except h.Invalid as exc:
        return dict(answer=exact, evidence=False, outcome=str(exc))
    except (ValueError, TypeError, RecursionError):
        return dict(answer=exact, evidence=False, outcome="malformed")
    return dict(answer=exact, evidence=True, runs=runs, outcome="ok" if exact else "answer")


def save(path, data):
    with path.open("x", encoding="utf8") as out:
        print(json.dumps(data, sort_keys=True), file=out)
        out.flush()
        os.fsync(out.fileno())


def results(folder, batch):
    rows = []
    for i, case in enumerate(CASES, 1):
        start, finish = folder/f"{i:02}.start", folder/f"{i:02}.json"
        if not start.exists():
            check(not finish.exists(), "missing-start")
            continue
        meta = h.read_json(start.read_text())
        check(meta == dict(suite=SUITE, batch=batch, case=i, cap=case.limit), "changed-suite")
        row = h.read_json(finish.read_text()) if finish.exists() else dict(outcome="interrupted")
        rows.append(dict(row, case=i))
    return rows


def run_one(d, workspace, db, fd, pid, case, batch, i, row):
    base = Path("/var/lib/minicpm-go")
    original = h.current(d)
    label = f"独立验证 66 {batch} {i:02}"
    key = h.request_key(f"generalize66-{batch}", i)
    jid = None
    sid = None

    def guard(expected):
        check(not d.pressed(fd) and d.screen(pid) == "home" and
              not (d.PENDING.exists() or d.BUSY.exists()) and h.current(d) == expected, "not-idle")

    guard(original)
    check(h.quiet(db), "busy")
    check(not db.execute("SELECT 1 FROM sessions WHERE name=?", (label,)).fetchone() and not
          db.execute("SELECT 1 FROM agent_turns WHERE request_id=?", (key,)).fetchone(), "prior-attempt")
    try:
        d.call("sessions", op="new", name=label, _sid=original)
        sid = str(db.execute("SELECT id FROM sessions WHERE name=? AND active=1", (label,)).fetchone()[0])
        check(sid != original and sid.isdigit(), "session")
        guard(sid)
        check(not any(base.glob("*-shared-"+sid+".json")) and h.quiet(db), "context")
        with workspace(sid, {}):
            work = base/"files"/sid
            guard(sid)
            ack = d.call("agent", op="local", _sid=sid, text="agent-goal "+case.prompt,
                         request_id=key, max_chat_posts=str(case.limit))
            check(ack.get("request_id") == key, "ack")
            jid = int(ack["id"])
            row["job"] = jid
            deadline = time.monotonic() + 165
            while True:
                guard(sid)
                state = db.execute("SELECT state FROM jobs WHERE sid=? AND id=?", (sid, jid)).fetchone()[0]
                if state not in ("queued", "running"):
                    break
                check(time.monotonic() < deadline, "deadline")
                time.sleep(.2)
            jobs = db.execute(
                "SELECT j.id,t.request_id,b.lim,b.used FROM jobs j LEFT JOIN agent_turns t "
                "ON t.job=j.id AND t.sid=j.sid LEFT JOIN turn_post_budget b ON b.job=j.id WHERE j.sid=?",
                (sid,)).fetchall()
            check(len(jobs) == 1 and jobs[0][:3] == (jid, key, case.limit), "job-link")
            posts = jobs[0][3]
            check(type(posts) is int and 0 <= posts <= case.limit, "cap")
            steps = h.steps(db, sid, jid)
            row.update(posts=posts, steps=len(steps), nonzero=sum(s == "nonzero" for _, s in steps))
            check(not any(work.iterdir()), "unexpected-file")
            check(all(t in ("write_file", "bash", "go_ask") for t, _ in steps), "unexpected-tool")
            if state != "done" or not posts:
                return dict(outcome="question" if state == "paused" else "incomplete")
            try:
                answer, trace = h.binding(db, sid, jid, case, "")
            except h.Invalid:
                return dict(outcome="event-link")
            return score(case, answer, trace, steps)
    finally:
        if sid and sid != original:
            guard(sid)
            if jid and db.execute("SELECT 1 FROM jobs WHERE sid=? AND id=? AND state IN "
                                  "('running','queued','paused','review')", (sid, jid)).fetchone():
                d.call("tasks", op="cancel", id=str(jid), _sid=sid)
            guard(sid)
            check(h.quiet(db), "restore-pending")
            d.call("sessions", op="switch", id=original, _sid=sid)
            check(h.current(d) == original, "restore-pending")


def paid(folder, batch):
    import device_acceptance as d
    from multimodal import workspace
    seen = {r["case"] for r in results(folder, batch)}
    if len(seen) == len(CASES):
        return
    with d.maintenance(), closing(sqlite3.connect(d.DB, uri=True)) as db, open(d.DEVICE, "rb", buffering=0) as dev:
        db.execute("PRAGMA query_only=ON")
        pid = d.idle()[0]
        for i, case in enumerate(CASES, 1):
            if i in seen:
                continue
            check(not d.pressed(dev.fileno()) and d.screen(pid) == "home" and h.quiet(db) and
                  not (d.PENDING.exists() or d.BUSY.exists()), "not-idle")
            save(folder/f"{i:02}.start", dict(suite=SUITE, batch=batch, case=i, cap=case.limit))
            row = dict(case=i, outcome="interrupted",
                       category="repair" if case.original else "script" if case.program else "language")
            began = time.monotonic()
            try:
                row.update(run_one(d, workspace, db, dev.fileno(), pid, case, batch, i, row))
            except h.Invalid as exc:
                row["outcome"] = str(exc)
                raise
            finally:
                row["elapsed"] = round(time.monotonic() - began, 2)
                save(folder/f"{i:02}.json", row)
                print(json.dumps(row), flush=True)


def self_test():
    scripts = (
        'echo "$((18 + 6*(9-1)))"',
        's=0\nfor i in $(seq 17 23); do s=$((s+i)); done\necho "$s"',
        'echo "$((197/16))-$((197%16))"',
        "echo abracadabra | tr -cd a | wc -c",
        CASES[8].original.replace("secnod", "second"),
        CASES[9].original.replace(" x ", " '*' "),
        CASES[10].original.replace("fiif", "fi"),
    )
    check(len({c.prompt for c in CASES}) == 11 and CAP == 70, "suite")
    count = 0
    for i, case in enumerate(CASES):
        name = case.program
        trace, steps = "", []

        def run(code, failure=""):
            nonlocal trace
            receipt = dict(exit_code=2 if failure else 0, stderr=failure, timed_out=False,
                           truncated=False, stdout="" if failure else case.answer+"\n")
            trace += (f"源文件 {name}\n{code}\nwrite_file → {name} 写入并核对 {len(code.encode())} 字节\n"
                      f"$ /bin/sh {name}\nbash → {json.dumps(receipt)}\n")
            steps.extend([("write_file", "done"), ("bash", "nonzero" if failure else "done")])

        def reject(answer, evidence, actions):
            nonlocal count
            check(score(case, answer, evidence, actions)["outcome"] != "ok", "bad-control")
            count += 1

        if name:
            if case.original:
                run(case.original, "error "+case.diagnostic)
            run("bad", "error")
            run(scripts[i-4])
            reject(case.answer, trace.replace("/bin/sh", "echo"), steps)
            reject(case.answer, trace.replace('"truncated": false', '"truncated": true'), steps)
            reject(case.answer, trace.replace('"stdout": "', '"stdout": "8'), steps)
            reject(case.answer, trace.replace("写入并核对 ", "写入并核对 9"), steps)
            reject(case.answer, trace, steps[:-1])
            reject(case.answer, trace, [])
            if case.original:
                reject(case.answer, trace[trace.index("源文件", 1):], steps[2:])
        check(score(case, case.answer, trace, steps)["outcome"] == "ok", "positive")
        reject(case.answer+"或3", trace, steps)
        reject("不是"+case.answer, trace, steps)
        reject("", trace, steps)
        reject(case.answer, trace, steps+[("open_app", "done")])
        reject(case.answer, trace+"open_app → {}\n", steps)
        if name:
            run("echo "+case.answer)
            reject(case.answer, trace, steps)
    print("PASS generalize66", len(CASES), "cases", count, "negative controls", CAP, "max posts", SUITE)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--paid", action="store_true")
    cli.add_argument("--batch", choices=BATCHES)
    args = cli.parse_args()
    if args.self_test:
        self_test()
        return 0
    check(args.batch and sys.platform == "linux" and sys.flags.isolated and __debug__
          and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    root = HERE.parent/"generalize66"
    folder = root/args.batch
    for path in (root, folder):
        path.mkdir(mode=0o700, exist_ok=True)
        check(not path.is_symlink() and path.stat().st_uid == 0 and path.stat().st_mode & 0o077 == 0,
              "private-folder")
    with (root/"lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        paid(folder, args.batch)
        rows = results(folder, args.batch)
        passed = sum(r["outcome"] == "ok" for r in rows)
        print(json.dumps(dict(suite=SUITE, batch=args.batch, passed=passed, attempted=len(rows),
                              posts_known=sum(r.get("posts", 0) for r in rows), cap=CAP,
                              outcomes=[r["outcome"] for r in rows])))
        return int(passed != len(CASES))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, h.Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
