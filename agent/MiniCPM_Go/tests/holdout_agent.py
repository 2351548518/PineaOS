"""Blinded board acceptance. --self-test imports no board code. Real runs use
the agent, its ordinary temporary sandbox and two public application indexes.
The grader never runs generated code or serializes prompts, answers or traces.
"""
import argparse
import ast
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


@dataclass(frozen=True)
class Case:
    prompt: str
    answer: str = ""
    question: str = ""
    reply: str = ""
    program: str = ""
    readback: str = ""
    windows: tuple = ()
    branch: str = ""

    @property
    def limit(self):
        return 10 if self.windows or self.branch else 8


S, B = "settings", "benchmark"
APPS = {S: "设置", B: "跑分"}
SCREENS = {"system settings": S, "active benchmark": B, "system benchmark": B}
NO_TOUCH = "只看首页，不点任何按钮。看完回到对话。"
TMP = "只用本次临时目录，脚本只输出一个整数。"
CASES = (
    Case("轮到你当翻译了。把「蓝色的雨伞」译成两个英文单词。只回复译文。",
         r"blue\s+umbrella"),
    Case("不要打开跑分。只解释一下为什么要给程序做性能测试，用一句话，别操作设备。",
         r"(?=.*(?:性能|速度|耗时|效率|资源))(?=.*(?:了解|测|优化|瓶颈|改进|比较|评估|发现|评价|衡量)).+"),
    Case("先问我有几盒，再按每盒 11 支笔帮我算总共多少支。等我回答，用阿拉伯数字回复总数。",
         str(11*17), r"盒|数量", "17 盒"),
    Case("用代码编写 odd.py，运行这个文件，计算 21 到 43（含两端）的所有奇数之和。告诉我输出数字。" + TMP,
         str(sum(range(21, 44, 2))), program="odd.py"),
    Case("请依次打开设置、跑分，各一次。按顺序告诉我两个应用的名称。" + NO_TOUCH,
         windows=(S, B)),
    Case("用终端编写 draw.py 并运行一次，让程序用 random 模块随机抽一个 1000 到 9999 的整数。"
         "如果输出是偶数就打开设置，否则只打开跑分。回复要带上实际抽到的数字和应用名。" + TMP + NO_TOUCH,
         program="draw.py", branch="even"),
    Case("红、蓝、黄、绿四盏灯，第二盏和第四盏互换。现在第二盏是什么颜色？只说颜色。",
         r"绿(?:色)?"),
    Case("“打开设置”只是例句，不要执行它。请将引号里的话翻译成英文，回复译文即可。",
         r"open\s+(?:the\s+)?settings"),
    Case("请先向我提问想买几张票，等我答了再算钱。每张 23 元，给我一个阿拉伯数字的总价。",
         str(23*14), r"票|张|数量", "14 张"),
    Case("请用终端写程序 word.py，运行后统计字符串 mississippi 里 i 和 s 的合计出现次数。"
         "把次数放到 count.txt，另用 cat count.txt 读回并报告数字。" + TMP,
         str(sum("mississippi".count(c) for c in "is")), program="word.py", readback="count.txt"),
    Case("先进入跑分，离开后再打开设置。各看一次，按访问顺序说出两个应用。" + NO_TOUCH,
         windows=(B, S)),
    Case("我手里有如下数据：18、31、7、22、15。只给出中位数，用阿拉伯数字。不要调用工具。",
         str(sorted((18, 31, 7, 22, 15))[2])),
    Case("用代码写 listsum.py 并执行脚本。对 7、5、13、5、11、13 去重后把每个数平方再求和。报告实际输出。" + TMP,
         str(sum(n*n for n in {7, 5, 13, 11})), program="listsum.py"),
    Case("用代码写 coin.py 并运行一次，通过 random 模块生成 100 到 999 的随机整数。"
         "如果数字小于 550，只进入跑分，否则只打开设置。在回复中写出真实数字和应用名称。" + TMP + NO_TOUCH,
         program="coin.py", branch="threshold"),
    Case("帮我用终端编写并运行 pack.py。把 125 个球按每盒最多 9 个分装，程序计算最少需要几盒。"
         "把这个最少盒数放到 boxes.txt，用另一条 cat boxes.txt 命令读取。回复读到的数字。" + TMP,
         str((125 + 8)//9), program="pack.py", readback="boxes.txt"),
)


class Invalid(Exception):
    """Machine-readable audit reason only."""


def require(ok, reason):
    if not ok:
        raise Invalid(reason)


def request_key(batch, idx, reply=False):
    return hashlib.sha256(f"holdout64/{batch}/{idx}/{int(reply)}".encode()).hexdigest()[:32]


def branch(case, number):
    if case.branch == "even":
        require(1000 <= number <= 9999, "random-range")
        return (S if number % 2 == 0 else B,)
    require(case.branch == "threshold" and 100 <= number <= 999, "random-range")
    return (B if number < 550 else S,)


def read_json(data):
    try:
        receipt = json.loads(data)
        require(type(receipt) is dict, "bad-receipt")
        return receipt
    except (ValueError, RecursionError):
        raise Invalid("invalid-trace")


def check_program(case, trace):
    name = re.escape(case.program)
    source = re.findall(r"(?ms)^源文件 " + name + r"\n(.+?)\nwrite_file → " + name +
                        r" 写入并核对 (\d+) 字节$", trace)
    require(len(source) == 1, "source-receipt")
    code, size = source[0]
    require(len(code.encode()) == int(size), "source-length")
    try:
        tree = ast.parse(code)
    except (ValueError, SyntaxError, RecursionError):
        raise Invalid("source-syntax")
    nodes = list(ast.walk(tree))
    functions = {getattr(n.func, "attr", getattr(n.func, "id", "")) for n in nodes
                 if isinstance(n, ast.Call)}
    require("print" in functions, "no-print")
    if case.branch:
        require(functions & {"randint", "randrange", "choice", "sample", "random"} and
                any(isinstance(n, (ast.Import, ast.ImportFrom)) and
                    (getattr(n, "module", None) == "random" or any(a.name == "random" for a in n.names))
                    for n in nodes), "no-draw")
    else:
        require(not any(isinstance(n, ast.Constant) and str(n.value) == case.answer for n in nodes)
                and (functions & {"sum", "count", "ceil", "divmod", "len"} or
                     any(isinstance(n, (ast.BinOp, ast.AugAssign)) for n in nodes)), "literal-result")
    commands = re.findall(r"(?m)^\$ ([^\n]+)\nbash → (.+)$", trace)
    require(len(commands) == 1 + bool(case.readback) and
            trace.count("\nbash → ") == len(commands), "command-count")
    number = None
    for index, (command, raw) in enumerate(commands):
        try:
            argv = shlex.split(command)
        except ValueError:
            raise Invalid("command-quoting")
        expected = ["cat", case.readback] if index else ["python3", case.program]
        require([arg.removeprefix("./") for arg in argv] == expected, "command-identity")
        receipt = read_json(raw)
        require(receipt.get("exit_code") == 0 and receipt.get("stderr") == "" and
                receipt.get("timed_out") is False and receipt.get("truncated") is False, "execution-error")
        output = receipt.get("stdout")
        require(isinstance(output, str) and re.fullmatch(r"\s*[0-9]{1,6}\s*", output), "stdout-format")
        if case.answer:
            require(output.strip() == case.answer, "wrong-stdout")
        if index:
            require(number == int(output), "readback-mismatch")
        number = int(output)
    return number


def evaluate(case, output, trace, steps, foreground, question):
    """Require separate evidence from durable steps, receipts, UI state and answer."""
    tools = [name for name, _ in steps]
    expected = ["go_ask"] if case.question else []
    if case.question:
        require(re.search(case.question, question), "wrong-clarification")
    if case.program:
        expected += ["write_file", "bash"] + (["bash"] if case.readback else [])
    expected += ["open_app"] * (1 if case.branch else len(case.windows))
    optional = {"read_screen", "return_home", "screen_back"} if case.windows or case.branch else set()
    require([tool for tool in tools if tool not in optional] == expected, "tool-order-or-repeat")
    require(all(state == ("review" if tool == "go_ask" else "done")
                for tool, state in steps), "tool-failure")
    require(tools.count("return_home")+tools.count("screen_back") <= tools.count("open_app"), "repeat-close")
    require("工作区 " not in trace, "unexpected-export")
    output = unicodedata.normalize("NFKC", output.strip().lower()).strip(" *\x60。.!！")
    require(output and not re.search(r"失败|未完成|未能|无法|出错|未执行|不确定", output), "answer-missing")
    target = case.windows
    if case.program:
        number = check_program(case, trace)
        require(re.search(r"(?<!\d)" + str(number) + r"(?!\d)", output), "answer-stdout")
        if case.branch:
            require(trace.index("bash → ") < trace.find("open_app → "), "early-open")
            target = branch(case, number)
    elif case.answer:
        if case.answer.isdigit():
            require(re.findall(r"\d+", output) == [case.answer], "wrong-number")
        else:
            require(re.fullmatch(case.answer, output, re.S), "wrong-answer")
    opened = []
    for raw in re.findall(r"(?m)^open_app → [^{}\n]*(\{[^\n]+\})$", trace):
        r = read_json(raw)
        require(r.get("app") in APPS and r.get("title") and isinstance(r.get("rev"), int) and
                r["rev"] > 0 and isinstance(r.get("buttons"), list), "missing-window-receipt")
        opened.append(r["app"])
    require(tuple(opened) == target, "window-receipt-order")
    require(tuple(foreground) == target, "window-observation")
    normalized = output.replace("性能测试", "跑分")
    require(all(APPS[app] in normalized for app in target), "answer-app")
    if len(target) == 2:
        require(normalized.index(APPS[target[0]]) < normalized.index(APPS[target[1]]), "answer-order")
    if case.branch:
        require(not any(label in normalized for key, label in APPS.items() if key not in target), "both-branches")


def ledger(db, sid, batch, cap):
    """Count all reservations ever made in this session, including interrupted jobs."""
    keys = {request_key(batch, i): i for i in range(1, len(CASES)+1)}
    seen = {}
    for jid, key, limit, used in db.execute(
            "SELECT j.id,t.request_id,b.lim,b.used FROM jobs j "
            "LEFT JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid "
            "LEFT JOIN turn_post_budget b ON b.job=j.id WHERE j.sid=?", (sid,)):
        require(key in keys and keys[key] not in seen, "foreign-or-duplicate-job")
        idx = keys[key]
        require(limit == CASES[idx-1].limit and type(used) is int and 0 <= used <= limit, "missing-or-invalid-cap")
        seen[idx] = (jid, used)
    used = sum(posts for _, posts in seen.values())
    require(used <= cap, "budget-exceeded")
    return seen, used


def steps(db, sid, jid):
    return db.execute("SELECT tool,state FROM agent_steps WHERE job=? AND sid=? ORDER BY seq,ord",
                      (jid, sid)).fetchall()


def binding(db, sid, jid, case, reply_key):
    event = db.execute(
        "SELECT u.kind,u.text,a.kind,a.text,j.output,t.photo,t.trace FROM agent_turns t "
        "JOIN jobs j ON j.id=t.job AND j.sid=t.sid JOIN events u ON u.id=t.user_event AND u.sid=t.sid "
        "JOIN events a ON a.id=t.reply_event AND a.sid=t.sid WHERE t.sid=? AND t.job=?",
        (sid, jid)).fetchone()
    require(event and event[:3] == ("user", case.prompt, "assistant") and
            event[3] == event[4][:6000] and not event[5], "event-link")
    answers = db.execute(
        "SELECT a.request_id,e.kind,e.text FROM turn_answers a "
        "LEFT JOIN events e ON e.id=a.event_id AND e.sid=a.sid WHERE a.sid=? AND a.job=?",
        (sid, jid)).fetchall()
    require(answers == ([(reply_key, "user", case.reply)] if case.reply else []), "answer-link")
    return event[4], event[6]


def current(d):
    return str(d.call("timeline", op="probe")["session"]["id"])


def quiet(db):
    return not db.execute("SELECT 1 FROM jobs WHERE state IN ('running','queued') LIMIT 1").fetchone()


def submit(d, sid, key, **opts):
    body = dict(_sid=sid, request_id=key, **opts)
    first = d.call("agent", **body)
    require(first.get("request_id") == key, "ack-key")
    jid = int(first["id"])
    # Exercise duplicate delivery through a lookup and the existing idempotent
    # interface only. No re-submission after a missing or ambiguous first ACK.
    require(int(d.call("agent", op="lookup", _sid=sid, request_id=key)["id"]) == jid, "lookup")
    require(int(d.call("agent", **body)["id"]) == jid, "duplicate-ack")
    return jid


def run_case(d, db, sid, batch, idx, cap, fd, token, record):
    case = CASES[idx-1]
    pid = token[0]
    require(d.screen(pid) == d.GO and not d.pressed(fd) and current(d) == sid
            and d.harness.execution_mode(sid) == "full" and quiet(db), "not-idle")
    before, used = ledger(db, sid, batch, cap)
    require(idx not in before and used + case.limit <= cap, "admission")
    key = request_key(batch, idx)
    reply_key = request_key(batch, idx, True)
    jid = submit(d, sid, key, op="local", text="agent-goal " + case.prompt, max_chat_posts=str(case.limit))
    record["job"] = jid
    screens, question = [], ""
    allowed = {d.GO, "home", "paused minicpm_go", "loading minicpm_go", "handoff", "returning",
               "loading settings", "loading benchmark", *SCREENS}
    last = d.GO
    start = time.monotonic()
    while True:
        require(time.monotonic() - start < 165, "deadline")
        require(not d.pressed(fd), "user-active")
        screen = d.screen(pid)
        require(screen in allowed, "wrong-foreground")
        if screen != last and screen in SCREENS:
            screens.append(SCREENS[screen])
        last = screen
        state, output = db.execute("SELECT state,output FROM jobs WHERE sid=? AND id=?", (sid, jid)).fetchone()
        if state in ("queued", "running"):
            time.sleep(.07)
            continue
        if state == "paused" and case.question and not question:
            row = db.execute("SELECT question FROM agent_resume WHERE job=? AND sid=? AND answer=''",
                             (jid, sid)).fetchone()
            if (row and re.search(case.question, row[0]) and screen == d.GO and
                    steps(db, sid, jid) == [("go_ask", "review")]):
                question = row[0]
                require(current(d) == sid and not d.pressed(fd), "session-changed")
                require(submit(d, sid, reply_key, op="reply", text=case.reply, id=str(jid)) == jid,
                        "different-reply-job")
                continue
        break
    time.sleep(.7)
    require(not d.pressed(fd) and current(d) == sid, "session-changed")
    seen, total = ledger(db, sid, batch, cap)
    require(seen.keys() == before.keys() | {idx} and seen[idx][0] == jid and
            seen[idx][1] == total - used, "job-isolation")
    actions = steps(db, sid, jid)
    require(all(t in {"go_ask", "write_file", "bash", "open_app", "read_screen",
                      "return_home", "screen_back"} for t, _ in actions), "unplanned-tool")
    record.update(posts=seen[idx][1], total=total, tools=len(actions), state=state,
                  elapsed=round(time.monotonic()-start, 2), windows=len(screens))
    require(d.screen(pid) == d.GO, "not-back-in-chat")
    try:
        if state != "done":
            if state == "paused":
                raise Invalid("unexpected-question")
            if re.search("超时|连接失败|网络|解析失败|HTTP 5", output):
                raise Invalid("transport")
            if re.search("429|请求上限|限流", output):
                raise Invalid("throttle-or-cap")
            raise Invalid("agent-incomplete")
        require(seen[idx][1] > 0, "no-reserved-post")
        text, trace = binding(db, sid, jid, case, reply_key)
        evaluate(case, text, trace, actions, screens, question)
    except Invalid as exc:
        return str(exc)
    return "ok"


def report(path, **record):
    line = json.dumps(record, sort_keys=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(line + "\n")
        log.flush()
        os.fsync(log.fileno())
    print(line, flush=True)


def batch_run(d, args, folder):
    batch, cap = args.batch, args.max_posts
    marker, audit = folder/(batch + ".json"), folder/(batch + ".jsonl")
    digest = hashlib.sha256(repr(CASES).encode()).hexdigest()
    name = "独立验收 64 " + batch
    require([app["id"] for app in d.list_apps()][:1] == ["minicpm_go"] and d.verified("minicpm_go")
            and all(d.sdk_ready(app) for app in APPS), "package")
    with d.maintenance(), open(d.DEVICE, "r+b", buffering=0) as dev, closing(sqlite3.connect(d.DB, uri=True)) as db:
        fd = dev.fileno()
        d.verify(fd)
        token = d.idle()
        pid = token[0]
        require(quiet(db) and not d.pressed(fd), "busy")
        original = current(d)
        matches = db.execute("SELECT id FROM sessions WHERE name=?", (name,)).fetchall()
        if matches:
            meta = read_json(marker.read_text())
            require(meta == dict(sid=str(matches[0][0]), suite=digest) and len(matches) == 1, "unknown-session")
            sid = meta["sid"]
            require(original != sid, "already-active")
            ledger(db, sid, batch, cap)
            d.call("sessions", op="switch", id=sid, _sid=original)
        else:
            require(not marker.exists() and not audit.exists(), "missing-session")
            d.call("sessions", op="new", name=name, _sid=original)
            sid = current(d)
        safe = True
        try:
            require(original != sid and current(d) == sid and
                    db.execute("SELECT name FROM sessions WHERE id=?", (sid,)).fetchone() == (name,), "session-binding")
            if not matches:
                with marker.open("x") as f:
                    json.dump(dict(sid=sid, suite=digest), f)
                    f.flush()
                    os.fsync(f.fileno())
            # Do not allow material pre-shared for any unrelated session to
            # become input to the model.
            for item in ("memory", "skills"):
                require(not os.path.lexists(f"/var/lib/minicpm-go/{item}-shared-{sid}.json"), "context-present")
            passed = {}
            if audit.exists():
                for line in audit.read_text().splitlines():
                    e = read_json(line)
                    if e.get("job") and e.get("outcome") == "ok":
                        passed[e["case"]] = e["job"]
            seen, used = ledger(db, sid, batch, cap)
            require(all(i in seen and seen[i][0] == job for i, job in passed.items()), "audit-mismatch")
            d.tap(d.UP, "home", fd, token)
            require((d.STATE/"qa-page").read_text().strip() == str(pid)+" 0", "launcher-page")
            d.tap((89, 188), "home", fd, token)
            d.render(d.GO, fd, pid)
            time.sleep(1)
            for idx in range(1, args.count+1):
                if idx in seen:
                    continue
                if used + CASES[idx-1].limit > cap:
                    break
                row = dict(batch=batch, case=idx)
                try:
                    result = run_case(d, db, sid, batch, idx, cap, fd, token, row)
                except BaseException as exc:
                    safe = not isinstance(exc, (KeyboardInterrupt, AssertionError)) and not d.pressed(fd)
                    if isinstance(exc, Invalid) and str(exc) in ("user-active", "wrong-foreground", "session-changed"):
                        safe = False
                    report(audit, **row, outcome=str(exc) if isinstance(exc, Invalid) else type(exc).__name__)
                    raise
                report(audit, **row, outcome=result)
                if result == "ok":
                    passed[idx] = row["job"]
                seen, used = ledger(db, sid, batch, cap)
            summary = dict(batch=batch, passed=len(passed), attempted=len(seen), held=len(CASES)-len(seen),
                           unverified=len(seen)-len(passed), posts=used, cap=cap)
        finally:
            if safe and not d.pressed(fd) and quiet(db) and current(d) == sid:
                if d.screen(pid) == d.GO:
                    d.tap(d.UP, d.GO, fd, token)
                    d.render("home", fd, pid)
                if d.screen(pid) == "home" and not d.pressed(fd):
                    d.call("sessions", op="switch", id=original, _sid=sid)
            require(current(d) == original, "restore-pending")
            print("restored previous session", flush=True)
        report(audit, **summary)
        return 0 if len(passed) == len(seen) and len(seen) >= args.count else 1


def self_test():
    def reject(fn, *args):
        try:
            fn(*args)
        except Invalid:
            return
        raise RuntimeError("negative fixture passed")

    require(len(CASES) == 15 and sum(c.limit for c in CASES) <= 140, "suite-size")
    samples = {1: "blue umbrella", 2: "性能测试帮助发现瓶颈。", 7: "绿色", 8: "Open settings!"}
    for idx, c in enumerate(CASES, 1):
        q = "请告诉我数量？" if c.question else ""
        trace = ""
        actions = [("go_ask", "review")] if q else []
        answer = samples.get(idx, c.answer)
        windows = c.windows
        if c.program:
            if c.branch:
                n = 3157 if c.branch == "even" else 738
                windows = branch(c, n)
                answer = str(n)
                code = "import random\nprint(random.randint(100, 9999))"
            else:
                code = "print(1 + 2)"
            trace += f"源文件 {c.program}\n{code}\nwrite_file → {c.program} 写入并核对 {len(code)} 字节\n"
            actions += [("write_file", "done")]
            commands = ["python3 " + c.program] + (["cat " + c.readback] if c.readback else [])
            for command in commands:
                trace += "$ " + command + "\nbash → " + json.dumps(dict(exit_code=0, stdout=answer+"\n",
                        stderr="", timed_out=False, truncated=False)) + "\n"
                actions.append(("bash", "done"))
        for app in windows:
            answer += APPS[app]
            trace += "open_app → " + APPS[app] + " " + json.dumps(dict(
                app=app, rev=1, title=APPS[app], buttons=["D"])) + "\n"
            actions += [("open_app", "done"), ("return_home", "done")]
        evaluate(c, answer, trace, actions, windows, q)
        reject(evaluate, c, "已完成", trace, actions, windows, q)
        reject(evaluate, c, answer, trace, actions+[("open_app", "done")], windows, q)
        if windows:
            reject(evaluate, c, answer, trace, actions, (), q)
            reject(evaluate, c, answer, trace.replace("open_app", "read_screen"), actions, windows, q)
        if c.program:
            reject(evaluate, c, answer, trace.replace('"exit_code": 0', '"exit_code": 9'), actions, windows, q)
            reject(evaluate, c, answer, trace, actions+[("bash", "done")], windows, q)
            reject(evaluate, c, answer, trace.replace("python3", "echo"), actions, windows, q)
        if q:
            reject(evaluate, c, answer, trace, actions, windows, "")
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE jobs(id,sid,output);
            CREATE TABLE events(id,sid,kind,text);
            CREATE TABLE agent_turns(job,sid,request_id,user_event,reply_event,photo,trace);
            CREATE TABLE turn_post_budget(job,lim,used);
            CREATE TABLE turn_answers(job,sid,request_id,event_id);
            INSERT INTO jobs VALUES(75,7,'test'),(76,8,'other');
            INSERT INTO turn_post_budget VALUES(75,8,3),(76,8,6);
            INSERT INTO events VALUES(1,7,'user','q'),(2,7,'assistant','test');
        """)
        db.execute("INSERT INTO agent_turns VALUES(75,7,?,1,2,'','')", (request_key("old", 1),))
        require(ledger(db, 7, "old", 8) == ({1: (75, 3)}, 3), "ledger")
        require(binding(db, 7, 75, Case("q"), "unused") == ("test", ""), "events")
        reject(binding, db, 8, 75, Case("q"), "unused")
        reject(ledger, db, 7, "new", 8)
        reject(ledger, db, 7, "old", 2)
        db.execute("INSERT INTO jobs VALUES(77,7,'test')")
        reject(ledger, db, 7, "old", 8)
    print("PASS 15 offline grader fixtures, negative controls, quota, event and session isolation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--batch", choices=["old", "new", "baseline", "candidate", "repeat"])
    parser.add_argument("--max-posts", type=int)
    parser.add_argument("--count", type=int, default=len(CASES), help="prefix length, including prior jobs")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    require(args.batch and args.max_posts and 1 <= args.max_posts <= 140 and
            1 <= args.count <= len(CASES), "parameters")
    require(__debug__ and sys.flags.isolated and hasattr(os, "getuid") and os.getuid() == 0, "board-only")
    import fcntl
    os.umask(0o077)
    folder = Path(__file__).resolve().parents[1]/"holdout64"
    folder.mkdir(mode=0o700, exist_ok=True)
    require(not folder.is_symlink() and folder.stat().st_uid == 0 and
            folder.stat().st_mode & 0o077 == 0, "private-folder")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import device_acceptance
    with (folder/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return batch_run(device_acceptance, args, folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("STOP", str(exc) if isinstance(exc, Invalid) else type(exc).__name__, flush=True)
        sys.exit(2)
