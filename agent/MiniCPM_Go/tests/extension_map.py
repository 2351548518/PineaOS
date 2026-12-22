"""Explicit synthetic-only MAP smoke test. Keep every test record in RAM."""

import sqlite3, sys, json, os, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import worker
from team_worker import execute


def team():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE jobs(id,sid,kind,verify,period,model,text,state,output)")
    db.execute("CREATE TABLE events(sid,kind,text,ts)")
    data = dict(
        name="算术核对",
        instruction="只要简短演算和答案",
        input="每盒6枚，7盒总共多少枚？用阿拉伯数字作答。",
        v=1,
        mode="parallel",
        roles=["乘法", "复查"],
    )
    db.execute(
        "INSERT INTO jobs VALUES(1,1,'chat',2,0,'MiniCPM5-2B',?,'running','')",
        (json.dumps(data, ensure_ascii=False),),
    )
    job = db.execute("SELECT * FROM jobs").fetchone()
    times = []

    def complete(body):
        assert not body.get("tools")
        times.append(body["model"])
        return worker.complete(body)

    start = time.monotonic()
    execute(db, job, complete)
    state, out = db.execute("SELECT state,output FROM jobs").fetchone()
    answer = db.execute("SELECT text FROM events WHERE kind IN ('assistant','error')").fetchone()[0]
    print("TEAM", state, round(time.monotonic() - start, 1), "s", times, answer[:100], flush=True)
    print("USAGE", [r[0] for r in db.execute("SELECT text FROM events WHERE kind='usage'")])
    assert (
        state == "done"
        and "42" in answer
        and len(times) == 5
        and all("【" + s + "】" in out for s in ("规划", "乘法", "复查", "复核"))
    )


def screen():
    from PIL import Image, ImageDraw, ImageFont
    import lens

    im = Image.new("RGB", (640, 480), "#ECF2F8")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/maixapp/share/font/SourceHanSansCN-Regular.otf", 30)
    d.text((30, 52), "示例面板", font=f, fill="#102B36")
    for x0, label, col in [(40, "上一页", "#5F7286"), (360, "下一页", "#007F71")]:
        d.rounded_rectangle((x0, 300, x0 + 240, 410), radius=24, fill=col)
        d.text((x0 + 120, 355), label, fill="white", font=f, anchor="mm")
    answer, point = lens.infer(im, "找绿色的下一页按钮，告诉我它的文字和中心位置。")
    print("LENS", answer[:132], point, flush=True)
    assert point and 360 <= point[0] <= 600 and 300 <= point[1] <= 410
    answer, point = lens.infer(im, "找灰色的上一页按钮。")
    print("LENS 2", answer[:132], point, flush=True)
    assert point and 40 <= point[0] <= 280 and 300 <= point[1] <= 410


if __name__ == "__main__":
    assert sys.argv[1] in ("--team", "--screen")
    sys.path.insert(0, str(Path(sys.argv[2]).resolve()))
    os.chdir("/var/lib/minicpm-go")
    (team if sys.argv[1] == "--team" else screen)()
