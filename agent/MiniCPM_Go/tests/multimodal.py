"""Synthetic MAP acceptance for the installed Agent. No taps, camera or audio I/O.

    python3 -IBu tests/multimodal.py --offline
    python3 -IBu tests/multimodal.py --paid colors

Paid mode runs ONE case. Stage device_acceptance.py and qa_voice.py alongside this
file in the normal device63 test tree. New session, no inherited conversation.
No expected answer, script, tool names or planned calls are in the request.
"""
import argparse
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

TESTS = Path(__file__).resolve().parent
DATA = Path("/var/lib/minicpm-go")
CAP = 8  # chat requests only; vision, O5 and VoxCPM2 are counted separately
# Two different arrangements; each side has a distinct label.
CARDS = {
    "tiles": (("RIVER", "#db263b"), ("CLOUD", "#175bd1")),
    "shapes": (("TIGER", "#088645"), ("MUSIC", "#f98011")),
}
# Spoken selector, expected audible cue, chosen card, transform.
CASES = {
    "colors": ("tiles", "我选红色。请问我选的是什么颜色？只回答颜色。", "红", 0, "reverse"),
    "sides": ("shapes", "我选右边。请问我选的是哪一边？只回答方向。", "右", 1, "sort"),
    "match": ("tiles", "我选蓝色。请问我选的是什么颜色？只回答颜色。", "蓝", 1, "sort"),
    "shapes": ("shapes", "我选圆形。请问我选的是什么形状？只回答形状。", "圆", 0, "reverse"),
    "vision": ("tiles", "", "蓝", 1, "reverse"),
}


def card(pattern):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (640, 400), "#f8fafc")
    pen = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 56)
    except OSError:
        font = ImageFont.load_default()
    for i, (word, color) in enumerate(CARDS[pattern]):
        x = 164 + i * 312
        shape = pen.ellipse if pattern == "shapes" and not i else pen.rectangle
        shape((x - 138, 62, x + 138, 338), fill=color)
        mask = Image.new("L", (400, 100))
        ImageDraw.Draw(mask).text((0, 0), word, font=font, fill=255)
        mask = mask.crop(mask.getbbox()).resize((202, 53), Image.Resampling.NEAREST if hasattr(Image, "Resampling") else 0)
        img.paste("#ffffff", (x - 101, 174, x + 101, 227), mask)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92, subsampling=0)
    jpeg = out.getvalue()
    assert 1024 < len(jpeg) <= 128 * 1024
    return jpeg


def assignment(name, stem):
    pattern, speech, cue, choice, operation = CASES[name]
    key = {"红": "颜色", "蓝": "颜色", "圆": "形状", "右": "左右方位"}[cue]
    task = f"请用视觉模型查看图片 {stem}.jpg，分别读出两个图形的{key}及其中的英文标签。"
    if speech:
        task += f"再用双工听录音 {stem}.pcm，根据语音选择的{key}找出对应的标签。"
    else:
        task += "选中蓝色图形的标签。"
    task += "将选中标签的英文字母" + ("倒序排列" if operation == "reverse" else "按字母表升序排列")
    task += "。写一个 Python 程序 result.py 完成这个变换，用终端运行，最后只回答打印出的大写单词。"
    word = CARDS[pattern][choice][0]
    expected = word[::-1] if operation == "reverse" else "".join(sorted(word))
    assert expected not in task and all(label not in task for label, _ in CARDS[pattern])
    return task, expected


def check_result(name, steps, trace, answer, expected):
    pattern, speech, cue, _, _ = CASES[name]
    success = [tool for tool, status in steps if status == "done"]
    media = ["go_vision"] + (["go_duplex"] if speech else [])
    assert all(success.count(tool) == 1 for tool in media)
    assert ("go_duplex" in success) == bool(speech)
    assert all(tool in media + ["write_file", "bash"] for tool in success)
    last_observation = max(success.index(tool) for tool in media)
    assert "write_file" in success[last_observation+1:]
    assert "bash" in success[success.index("write_file", last_observation+1)+1:]
    assert all(status not in {"running", "unknown", "skipped"} for _, status in steps)

    def receipt(tool):
        return trace.split(tool + " → ", 1)[1].split("\n", 1)[0]

    # Do not accept an answer copied from a task summary or an unused program.
    # A successful native tool, its actual observation and stdout must agree.
    visual = trace.split("go_vision → ", 1)[1]
    visual = re.split(r"\n(?:go_\w+ → |调度模型 |源文件 |\$ |write_file → |bash → )", visual)[0]
    assert all(label in visual.upper() for label, _ in CARDS[pattern])
    if speech:
        assert cue in receipt("go_duplex")
    assert re.search(r"(?m)^\$ (?:/usr/bin/)?python3?(?:\s+-[A-Za-z]+)*\s+['\"]?(?:\./)?result\.py\b", trace)
    outputs = [json.loads(line[len("bash → "):]) for line in trace.splitlines() if line.startswith("bash → ")]
    assert outputs and any(r["exit_code"] == 0 and not r["timed_out"] and
                           expected in r["stdout"].split() for r in outputs)
    assert re.search(r"(?<![A-Za-z])" + expected + r"(?![A-Za-z])", answer)


def offline():
    from PIL import Image

    for name, (pattern, speech, cue, _, _) in CASES.items():
        with Image.open(io.BytesIO(card(pattern))) as image:
            assert image.size == (640, 400) and image.format == "JPEG"
            image.verify()
        goal, expected = assignment(name, "sample")
        assert (".pcm" in goal) == bool(speech)
        steps = [("go_vision", "done")]
        trace = "go_vision → " + "\n".join(label for label, _ in CARDS[pattern])
        if speech:
            steps.append(("go_duplex", "done"))
            trace += "\ngo_duplex → " + cue
        steps.extend([("write_file", "done"), ("bash", "done")])
        trace += "\n源文件 result.py\n$ python3 result.py\nbash → " + json.dumps(
            dict(stdout=expected + "\n", timed_out=False, exit_code=0))
        check_result(name, steps, trace, expected, expected)
        for wrong_steps, wrong_trace in [(steps[:-1], trace), (steps, trace.replace(expected, "FAIL"))]:
            try:
                check_result(name, wrong_steps, wrong_trace, expected, expected)
            except AssertionError:
                continue
            raise AssertionError("accepted missing evidence")
    print("PASS synthetic JPEGs, tasks and positive/negative oracle fixtures only")


@contextmanager
def workspace(sid, samples):
    import pwd

    assert re.fullmatch(r"[1-9][0-9]{0,17}", sid)
    owner = pwd.getpwnam("minicpm-go")
    base = DATA / "files"
    assert base.resolve(strict=True) == base
    work = base / sid
    # Never populate an old session's workspace.
    work.mkdir(mode=0o700)
    os.chown(work, owner.pw_uid, owner.pw_gid)
    fd = os.open(work, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    made = {}
    try:
        for key, content in samples.items():
            assert re.fullmatch(r"m[a-f0-9]{16}\.(?:jpg|pcm)", key)
            raw = os.open(key, os.O_EXCL | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(raw, "wb") as out:
                made[key] = os.fstat(out.fileno())
                out.write(content)
                out.flush()
                os.fchown(out.fileno(), owner.pw_uid, owner.pw_gid)
        yield
    finally:
        try:
            for key, original in made.items():
                try:
                    st = os.stat(key, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if os.path.samestat(st, original):
                    os.unlink(key, dir_fd=fd)
        finally:
            os.close(fd)


def paid(name):
    if sys.platform != "linux" or os.getuid() != 0:
        raise RuntimeError("paired idle board only")
    sys.path.insert(0, str(TESTS))
    import device_acceptance as device
    import qa_voice as voice

    pattern, speech, _, _, _ = CASES[name]
    stem = "m" + secrets.token_hex(8)
    task, expected = assignment(name, stem)
    samples = {stem + ".jpg": card(pattern)}
    os.umask(0o077)
    call = device.call

    def active():
        return str(call("timeline", op="probe")["session"]["id"])

    with device.maintenance(), open(device.DEVICE, "rb", buffering=0) as touch, \
            closing(sqlite3.connect(device.DB, uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        pid = device.idle()[0]
        original = active()

        def verify(sid):
            assert not device.pressed(touch.fileno()) and device.screen(pid) == "home"
            assert active() == sid and not (device.PENDING.exists() or device.BUSY.exists())

        verify(original)
        if speech:
            voice.PROMPT = speech
            raw = voice.speech(DATA)
            assert 32000 <= len(raw) <= 12 * 32000 and not len(raw) % 2
            samples[stem + ".pcm"] = raw
        verify(original)
        label = "合成联调 64 " + secrets.token_hex(5)
        call("sessions", op="new", name=label, _sid=original)
        row = db.execute("SELECT id FROM sessions WHERE name=? AND active=1", (label,)).fetchone()
        assert row and str(row[0]) != original
        sid = str(row[0])
        jid = None
        try:
            verify(sid)
            assert not any(DATA.glob("*-shared-" + sid + ".json"))
            assert device.harness.execution_mode(sid) == "full"
            with workspace(sid, samples):
                request_id = secrets.token_hex(16)
                started = time.monotonic()
                ack = call("agent", op="local", _sid=sid, text="agent-goal " + task,
                           request_id=request_id, max_chat_posts=str(CAP))
                jid = str(ack["id"])
                assert ack["request_id"] == request_id
                print("start", name, "job", jid, flush=True)
                while time.monotonic() - started < 125:
                    verify(sid)
                    row = db.execute("SELECT state FROM jobs WHERE sid=? AND id=?", (sid, jid)).fetchone()
                    if row[0] not in {"queued", "running"}:
                        break
                    time.sleep(.25)
                else:
                    raise TimeoutError
                result = call("tasks", op="get", id=jid, _sid=sid)
                steps = db.execute("SELECT tool,state FROM agent_steps WHERE sid=? AND job=? ORDER BY seq,ord",
                                   (sid, jid)).fetchall()
                used, limit = db.execute("SELECT used,lim FROM turn_post_budget WHERE job=?", (jid,)).fetchone()
                print(name, result["state"], "steps", steps, "chat", used, "of", limit,
                      "seconds", round(time.monotonic()-started, 1), flush=True)
                assert 0 < used <= limit == CAP and result["state"] == "done"
                check_result(name, steps, result["trace"], result["output"], expected)
        finally:
            try:
                if jid and db.execute("SELECT 1 FROM jobs WHERE sid=? AND id=? AND state IN "
                                      "('running','queued','paused','review')", (sid, jid)).fetchone():
                    call("tasks", op="cancel", id=jid, _sid=sid)
            finally:
                if active() == sid and not device.pressed(touch.fileno()) and device.screen(pid) == "home":
                    call("sessions", op="switch", id=original, _sid=sid)
                    assert active() == original
                    print("restored previous session", flush=True)
    print("PASS", name, "verified media observations, code execution and answer", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--paid", choices=CASES)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("checks required")
    try:
        offline() if args.offline else paid(args.paid)
    except Exception as exc:
        # Do not print HTTP response bodies, exception messages or locals.
        tb = exc.__traceback__
        while tb.tb_next and tb.tb_next.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        print("FAILED", type(exc).__name__, tb.tb_frame.f_code.co_name, tb.tb_lineno)
        raise SystemExit(1)
