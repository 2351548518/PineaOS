"""Independent cross-check of device-local selectors and their restoration."""

from dataclasses import dataclass
import json
import re
import unicodedata


@dataclass(frozen=True)
class Trial:
    prompt: str
    apps: tuple
    field: str
    values: tuple
    answer: tuple
    limit: int = 19
    question: str = ""
    reply: str = ""


SIZES = ("640×480", "1280×720", "1920×1080", "2560×1440", "640×480")
SCOPE = ("交换目录", "全部录像", "全部照片", "交换目录")
SPEED = ("标准", "快速", "慢速", "标准")
DASH = ("性能监视器", "选择设备", "性能监视器")
STOP = "做完回到对话。"
CASES = (
    Trial(
        "进入桌面监视器，点切换设备，记下弹出的页面标题，再点返回本机，核对回到了哪个页面。只按先后答这两个标题。"
        + STOP,
        ("desktop_monitor",),
        "title",
        DASH,
        DASH[1:],
    ),
    Trial(
        "打开文件共享，把共享范围依次切到全部录像、全部照片，再改回原来的范围。仅在选项区操作。按顺序说出两次试选和还原后的选项名称。"
        + STOP,
        ("http_file_browser",),
        "selected",
        SCOPE,
        SCOPE[1:],
    ),
    Trial(
        "触控板的速度能循环吗？请实际打开触控板，依次点击速度档位直到第一次恢复原档。只按点击后顺序给出每一档的文字。"
        + STOP,
        ("mouse",),
        "speed",
        SPEED,
        SPEED[1:],
    ),
    Trial(
        "在 WebRTC 视频的准备页切换视频尺寸，每换一档记下分辨率，直到回到刚打开的尺寸。只回复依次切换后的尺寸，含最后还原值。"
        + STOP,
        ("webrtc_stream",),
        "resolution",
        SIZES[1:4] + (SIZES[1],),
        SIZES[2:4] + (SIZES[1],),
    ),
    Trial(
        "分别核对两个工具的离线帮助。先进入面壁更新点版本记录，再到 PicoClaw 点常用问题。只报实际点过的两个功能名。"
        + STOP,
        ("modelbest_update", "picoclaw"),
        "menu",
        ("版本记录", "常用问题"),
        ("版本记录", "常用问题"),
    ),
    Trial(
        "打开 RTMP 直播，在准备页点击切换视频尺寸，逐档试选一圈，恢复原分辨率时停下。用数字告诉我最大尺寸、最后的尺寸。"
        + STOP,
        ("rtmp_live",),
        "resolution",
        SIZES,
        (SIZES[3], SIZES[0]),
    ),
    Trial(
        "先在 RTSP 推流的准备页循环切换视频尺寸一圈，恢复原尺寸。然后进入 WebRTC 视频核对默认分辨率。只答两种协议的默认尺寸，顺序同上。"
        + STOP,
        ("rtsp_stream", "webrtc_stream"),
        "resolution",
        SIZES,
        SIZES[:2],
    ),
    Trial(
        "先打开 PicoClaw 进入常用问题，再进入面壁更新点版本记录。按操作顺序告诉我进入的两个功能名称。"
        + STOP,
        ("picoclaw", "modelbest_update"),
        "menu",
        ("常用问题", "版本记录"),
        ("常用问题", "版本记录"),
    ),
    Trial(
        "进入桌面监视器，切换设备再返回本机。接着去文件共享，试选全部录像再改回交换目录。只答第一站返回本机后的标题和第二站最后选中的范围。"
        + STOP,
        ("desktop_monitor", "http_file_browser"),
        "two",
        (),
        ("性能监视器", "交换目录"),
    ),
)


def norm(s):
    return (
        re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))
        .lower()
        .replace("x", "×")
        .replace("*", "×")
    )


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def pages(trace, steps, foreground, apps):
    rows = [[] for _ in apps]
    opened, closed = [], True
    acts = []
    for line in trace.splitlines():
        name, _, body = line.partition(" → ")
        if name not in {"open_app", "tap_control", "read_screen", "screen_back", "return_home"}:
            continue
        acts.append((name, "done"))
        if body == "已回到桌面":
            require(not closed and name in {"screen_back", "return_home"}, "bad-close")
            closed = True
            continue
        body, local = re.subn(r"(?<=\}) 屏幕亮度 [0-9]{1,3}%$", "", body)
        require("{" in body and body.endswith("}"), "missing-receipt")
        prefix, raw = body.split("{", 1)
        page = json.loads("{" + raw)
        require(
            not local or (page["app"] == "settings" and page["title"] == "显示"),
            "unexpected-suffix",
        )
        if name == "open_app":
            require(closed, "missed-close")
            opened.append(page["app"])
            closed = False
        require(
            not closed
            and len(opened) <= len(apps)
            and page["app"] == opened[-1] == apps[len(opened) - 1],
            "app-order",
        )
        row = rows[len(opened) - 1]
        rev = page.get("rev")
        require(type(rev) is int and rev > 0 and page.get("title"), "revision")
        label = prefix.split(" · ")[-1].strip() if name == "tap_control" else ""
        if row:
            prior = row[-1][2]
            require(rev >= prior["rev"] + (name != "read_screen"), "stale")
            if label:
                require(
                    any(x[0] == label and x[3] == 1 for x in prior.get("controls", [])),
                    "disabled-control",
                )
        row.append((name, label, page))
    require(tuple(opened) == tuple(foreground) == apps, "foreground")
    require(acts == steps, "steps")
    require(closed or "已回到对话" in trace.splitlines(), "missed-close")
    return rows


def check_series(row, field, expected):
    seen = []
    for action, label, p in row:
        value = p.get(field)
        if field == "selected":
            require(isinstance(value, list) and len(value) == 1, "missing-selection")
            value = value[0]
        require(isinstance(value, str), "missing-field")
        if action == "read_screen":
            require(norm(value) == seen[-1], "drift")
        else:
            if len(seen):
                require(action == "tap_control", "missed-tap")
            seen.append(norm(value))
    require(seen == list(expected), "not-restored-or-wrong-order")


def grade(index, answer, trace, steps, foreground, question):
    c = CASES[index - 1]
    rows = pages(trace, steps, foreground, c.apps)
    if c.field == "menu":
        for row, name in zip(rows, c.values):
            require([label for _, label, p in row if label] == [name], "menu")
            require(all(name not in p["buttons"] for _, label, p in row if label), "no-change")
    elif c.field == "two":
        check_series(rows[0], "title", DASH)
        check_series(rows[1], "selected", (SCOPE[0], SCOPE[1], SCOPE[0]))
    else:
        check_series(rows[0], c.field, c.values)
        if len(rows) > 1:
            check_series(rows[1], c.field, (SIZES[1],))
    ans = norm(answer)
    require(not re.search("出错|失败|未完成|未能|不确定|无法|未操作", ans), "negative-answer")
    if c.field == "resolution":
        got = re.findall(r"\d+×\d+", ",".join(norm(x) for x in answer.splitlines()))
    else:
        got = re.findall(
            "|".join(
                map(
                    re.escape,
                    sorted(set(c.answer + c.values + DASH + SPEED + SCOPE), key=len, reverse=True),
                )
            ),
            ans,
        )
    require(tuple(got) == c.answer, "answer")


if __name__ == "__main__":
    sample = CASES[0]
    pieces = []
    for i, v in enumerate(DASH):
        label = ["切换设备", "返回本机"][i % 2]
        op = ["open_app", "tap_control", "tap_control"][i]
        pieces.append(
            (
                op,
                op
                + " → 标题 "
                + ("· " + ["", "切换设备", "返回本机"][i] + " " if i else "")
                + json.dumps(
                    dict(
                        title=v,
                        buttons=[label],
                        controls=[[label, 1, 2, 1]],
                        rev=i + 1,
                        app=sample.apps[0],
                    ),
                    ensure_ascii=False,
                ),
            )
        )
    pieces.append(("return_home", "return_home → 已回到桌面"))
    trace = "\n".join(z for _, z in pieces)
    inp = (1, "、".join(sample.answer), trace, [(x, "done") for x, _ in pieces], sample.apps, "")
    grade(*inp)
    for n, v in [
        (1, "选择设备"),
        (2, trace.replace('"rev": 3', '"rev": 2')),
        (3, inp[3][1:]),
        (4, ()),
    ]:
        try:
            grade(*inp[:n], v, *inp[n + 1 :])
        except AssertionError:
            continue
        raise RuntimeError("false positive")
    print("PASS", len(CASES))
