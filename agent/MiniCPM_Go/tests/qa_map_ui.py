"""Real MAP acceptance on a supervised board. Only test data, never real chat.
Use a root-owned, read-only executable directory. Each episode has a fresh,
private unprivileged SQLite DB. The global limit is also enforced by curl.
"""

import fcntl, json, os, pwd, re, select, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
from contextlib import closing

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from qa_goals import BY_ID, score
from qa_local import SCHEMA

DIR = Path("/run/mgo53-fixture")
COUNT = DIR / ".calls"
GO = "minicpm-go"
DESK = Path("/root/pinea-v022-session/desk")
REQ = Path("/var/lib/minicpm-go/desktop.request")


def report(data):
    print(json.dumps(data, separators=(",", ":"), ensure_ascii=False), flush=True)


def execute():
    assert pwd.getpwuid(os.getuid()).pw_name == GO
    key = os.open("/var/lib/minicpm-go/map.key", os.O_RDONLY | os.O_NOFOLLOW)
    if key != 3:
        os.dup2(key, 3)
        os.close(key)
    os.set_inheritable(3, True)
    os.execv(str(HERE / "window53"), ["window53", "1"])


def episode(case):
    assert pwd.getpwuid(os.getuid()).pw_name == GO
    t = time.monotonic()
    before = COUNT.stat().st_size
    events = []
    with tempfile.TemporaryDirectory(dir=DIR) as scratch:
        root = Path(scratch)
        (root / "files").mkdir(mode=0o700)
        with closing(sqlite3.connect(root / "go.db")) as db:
            db.executescript(SCHEMA)
            db.execute(
                "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES(1,1,'chat',?,'Local','running',0,0,1,4)",
                ("agent-goal " + case["goal"],),
            )
            db.execute("INSERT INTO agent_resume(job,sid) VALUES(1,1)")
            db.commit()
            for seg in range(3):
                p = subprocess.run(
                    [sys.executable, "-IB", __file__, "--exec"],
                    cwd=scratch,
                    stdout=subprocess.PIPE,
                    stdin=subprocess.DEVNULL,
                    timeout=100,
                    check=True,
                )
                for line in p.stdout.splitlines():
                    e = json.loads(line)
                    assert "local" not in e.get("obs", {})
                    events.append(e)
                job = db.execute("SELECT state,output,due FROM jobs WHERE id=1").fetchone()
                if job[0] != "queued" or job[2] > time.time() + 1:
                    break
                db.execute("UPDATE jobs SET state='running' WHERE id=1")
                db.commit()
            state = job[0]
            errors = [
                s
                for s in (
                    "MAP HTTP 429",
                    "MAP HTTP 401",
                    "MAP HTTP 403",
                    "MAP 网络连接失败",
                    "未声明的工具",
                    "页面已更新",
                    "无法确认执行记录",
                    "控件数据异常",
                    "未收到新页面回执",
                    "上一步回执不明",
                    "无有效回执",
                    "工具执行结果未知",
                    "没有实际设备操作回执",
                    "任务未完成",
                    "无效的模型响应",
                )
                if s in job[1]
            ]
            errors.extend(
                s
                for s in (
                    "MAP 域名解析",
                    "MAP 无法建立连接",
                    "MAP 建立连接",
                    "MAP 安全连接",
                    "MAP 证书验证",
                    "MAP 发送",
                    "MAP 传输",
                    "MAP 等待回复",
                    "MAP 接收回复",
                    "MAP 回复中断",
                    "MAP 请求失败",
                )
                if s in job[1]
            )
            errors.extend(
                s
                for s in (
                    "模型请求失败",
                    "模型输出被截断",
                    "任务或模型返回格式无效",
                    "未收到返回桌面回执",
                    "离开应用前未核对",
                    "条件分支仍缺少",
                    "缺少显示页",
                    "工具未执行完成",
                    "工具次数已用完",
                )
                if s in job[1]
            )
            steps = [
                list(row)
                for row in db.execute("SELECT tool,state FROM agent_steps WHERE job=1 ORDER BY seq")
            ]
            result = score(
                case,
                events,
                dict(state=state, home=bool(events) and events[-1].get("obs") == "home"),
            )
            report(
                dict(
                    case=case["id"],
                    state=state,
                    events=events,
                    steps=steps,
                    errors=errors,
                    **result,
                    seconds=round(time.monotonic() - t, 2),
                    requests=COUNT.stat().st_size - before,
                    total=COUNT.stat().st_size,
                )
            )


def batch(names):
    assert os.geteuid() == 0
    sys.path[:0] = [str(DESK / "tools"), str(DESK / "tests"), "/maixapp/apps/minicpm_go"]
    import device
    import release_service_isolation as v

    with open("/run/mgo53-qa.lock", "a") as lock, device.DEVICE_OPEN() as fd:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        home = v.idle()

        def idle():
            if select.select([fd], [], [], 0)[0] or device.pressed(fd.fileno()):
                raise RuntimeError("physical contact")
            return (
                device.state() == home
                and not os.path.lexists(REQ)
                and not device.remaining()
                and not device.BUSY.exists()
                and not device.PENDING.exists()
            )

        for name in names:
            assert name in BY_ID
            assert idle() and COUNT.stat().st_size <= 525
            time.sleep(0.32)
            assert idle() and v.idle() == home
            p = subprocess.run(
                [
                    "/usr/sbin/runuser",
                    "-u",
                    GO,
                    "--",
                    sys.executable,
                    "-IB",
                    __file__,
                    "--episode",
                    name,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                check=True,
                timeout=318,
            )
            row = json.loads(p.stdout)
            end = time.monotonic() + 26
            while not idle() and time.monotonic() < end:
                time.sleep(0.1)
            row["desktop_idle"] = idle()
            report(row)
            if not row["desktop_idle"]:
                break
            if "MAP HTTP 429" in row["errors"]:
                time.sleep(64)
            elif any(x.startswith("MAP ") for x in row["errors"]):
                break
            else:
                # Space unattended trials at the desktop, never while the
                # camera or another app holds a live foreground lease.
                time.sleep(max(0, 2.48 * row["requests"] - row["seconds"]))


if __name__ == "__main__":
    assert __debug__
    os.umask(0o077)
    if sys.argv[1] == "--exec":
        execute()
    elif sys.argv[1] == "--episode":
        episode(BY_ID[sys.argv[2]])
    elif sys.argv[1] == "--batch":
        batch(sys.argv[2].split(","))
    else:
        raise SystemExit("Unknown test option")
