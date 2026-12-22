"""One synthetic, single-request chat per model. Requires prior consent for two API calls."""

import sys, os, tempfile, pwd, sqlite3, time, subprocess
from pathlib import Path
from contextlib import closing

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from qa_local import SCHEMA

assert pwd.getpwuid(os.getuid()).pw_name == "minicpm-go"
if sys.argv[1:] == ["--run"]:
    fd = os.open("/var/lib/minicpm-go/map.key", os.O_RDONLY | os.O_NOFOLLOW)
    if fd != 3:
        os.dup2(fd, 3)
        os.close(fd)
    os.set_inheritable(3, True)
    os.execv(str(HERE / "agent-once"), ["agent-once"])
assert sys.argv[1:] in (["MiniCPM5-2B"], ["MiniCPM5-1B"])
for model in sys.argv[1:]:
    with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(tmp + "/go.db")) as db:
        root = Path(tmp)
        (root / "files").mkdir(mode=0o700)
        (root / ".calls").write_bytes(b"+" * 29)
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES(1,1,'chat',?,?,'running',0,0,0,5)",
            ("你好，请只回答四加五的结果，不调用工具。", model),
        )
        db.execute("INSERT INTO agent_resume(job,sid) VALUES(1,1)")
        db.commit()
        t = time.monotonic()
        subprocess.run([sys.executable, "-IB", __file__, "--run"], cwd=tmp, timeout=58, check=True)
        state, answer = db.execute("select state,output from jobs where id=1").fetchone()
        print(
            model,
            "state",
            state,
            "nonempty",
            bool(answer),
            "expected",
            "9" in answer or "九" in answer,
            "requests",
            (root / ".calls").stat().st_size - 29,
            "time",
            round(time.monotonic() - t, 3),
            flush=True,
        )
        if state != "done":
            tags = (
                "MAP HTTP",
                "MAP 等待",
                "MAP 连接",
                "MAP 域名",
                "MAP 安全",
                "MAP 证书",
                "MAP 无法",
                "MAP 回复",
                "MAP 接收",
                "模型输出被截断",
                "模型请求失败",
                "任务或模型返回格式无效",
                "未声明的工具",
            )
            print("error", next((tag for tag in tags if tag in answer), "other"), flush=True)
        assert (root / ".calls").stat().st_size <= 30
