"""Run with python3 -IBu offscreen.py --installed [--apps camera,photos].
Windows audit only: python -IB offscreen.py --audit

Real ABI-16 Rust app state machines and their own control trees. No application
host, device adapters, IPC, display, user media, network or model calls. A
'request' is an expected *string*, never dispatched. Synthetic replies are
supplied explicitly. This is not an end-to-end Agent or hardware success rate.
"""

import argparse
import ast
import ctypes as c
import hashlib
import json
from pathlib import Path
import sys
import zlib


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def req(name, value=""):
    return "request\n" + name + "\n" + value


DRAW = "redraw"
P = c.c_void_p
I = c.c_int32
N = c.c_size_t
RASTER = c.CFUNCTYPE(I, I, P, N, I, I, P)
ABI = {
    "pd_abi": (c.c_uint32,),
    "pd_start": (P, c.c_char_p, N),
    "pd_event": (c.c_ssize_t, P, I, I, I, I, I, c.c_uint64, c.c_char_p, N, c.POINTER(P)),
    "pd_watch51": (None, P, I),
    "pd_tree51": (N, P, c.POINTER(P)),
    "pd_frame": (P, P, RASTER),
    "pd_close": (None, P),
}


class Page:
    def __init__(self, name, path):
        self.app = name
        self.steps = self.inputs = self.requests = self.frames = self.checks = 0
        self.states = set()
        self.last = "start"
        self.lib = c.CDLL(str(path))
        for fn, (ret, *args) in ABI.items():
            func = getattr(self.lib, fn)
            func.restype = ret
            func.argtypes = args
        check(self.lib.pd_abi() == 16, "ABI")
        # Observe draw commands without opening media files or a font engine.
        self.labels = []
        labels = self.labels

        @RASTER
        def raster(kind, ptr, size, width, height, bitmap):
            if kind == 0:
                labels.append(c.string_at(ptr, size).decode("utf8", "replace"))
            return 0

        self.raster = raster

    def __enter__(self):
        self.h = self.lib.pd_start(self.app.encode(), len(self.app))
        check(self.h, "start")
        self.lib.pd_watch51(self.h, 1)
        return self

    def __exit__(self, *unused):
        self.lib.pd_close(self.h)
        self.h = None

    def verify(self, condition, label):
        check(condition, label)
        self.checks += 1

    def frame(self):
        self.labels.clear()
        ptr = self.lib.pd_frame(self.h, self.raster)
        check(ptr, "null frame")
        crc = zlib.crc32(c.string_at(ptr, 640 * 480 * 3))
        buf = P()
        size = self.lib.pd_tree51(self.h, c.byref(buf))
        check(size <= 4096, "tree too large")
        rows = c.string_at(buf, size).decode().splitlines() if size else []
        self.nodes = []
        for row in rows:
            role, x, y, active, name = row.split(" ", 4)
            check(0 <= int(x) < 640 and 0 <= int(y) < 480 and active in ("0", "1"), "bad node")
            self.nodes.append((name, int(x), int(y), active == "1", role))
        self.state = (crc, tuple(self.nodes), tuple(self.labels))
        self.states.add(self.state)
        self.frames += 1
        return self.state

    def event(self, op, expected=DRAW, x=0, y=0, dx=0, dy=0, data=""):
        # No hold events and no tick-driven background workers. Gallery must
        # never scan a directory, including during a failing test.
        check(op in (1, 3, 4, 5) or op == 0 and self.app == "camera", "forbidden input")
        self.last = (op, x, y, data.partition("\n")[0])
        self.steps += 1
        self.inputs += int(op in (1, 3, 4))
        raw = data.encode()
        buf = P()
        size = self.lib.pd_event(self.h, op, x, y, dx, dy, 1, raw, len(raw), c.byref(buf))
        check(0 <= size <= 4096, "invalid response")
        result = c.string_at(buf, size).decode() if size else ""
        self.requests += int(result.startswith("request\n"))
        self.verify(result == expected, f"expected {expected!r}, got {result!r}")
        if result != "home":
            self.frame()

    def data(self, key, value, expected=DRAW):
        self.event(5, expected, data=key + "\n" + value)

    def tap(self, x, y, expected=DRAW):
        self.event(1, expected, x, y)

    def back(self, expected=DRAW):
        self.event(4, expected)

    def node(self, name, on=None):
        hits = [n for n in self.nodes if n[0] == name]
        self.verify(len(hits) == 1, f"expected unique {name!r}, got {len(hits)}")
        if on is not None:
            self.verify(hits[0][3] == on, f"state {name!r}")
        return hits[0]

    def click(self, name, expected=DRAW):
        _, x, y, _, role = self.node(name)
        check(role in ("button", "menu", "option", "resolution", "tile"), "noninteractive")
        self.tap(x, y, expected)

    def text(self, fragment):
        self.verify(any(fragment in label for label in self.labels), "missing text " + fragment)

    def restore(self, snapshot):
        self.verify(self.state == snapshot, "frame, labels or controls not restored")

    def freeze(self, start="暂停", stop="继续"):
        self.click(start, req("freeze", "1"))
        self.click(stop, req("freeze", "0"))
        self.node(start)


# Verify interaction contracts, never the generated text of a model.
def studio(p):
    p.data("ready", "local\n")
    base = p.state
    first = next(a for a, *rest in p.nodes if a.endswith("  ›"))
    p.click(first)
    p.node("选择模式")
    options = [a for a, _, _, _, role in p.nodes if role == "option"]
    p.verify(len(options) >= 2 and first == options[0] + "  ›", "initial option")
    p.node(options[0], True)
    p.click(options[-1], req("ai", "clear"))
    p.click(options[-1] + "  ›")
    p.node(options[-1], True)
    p.node(options[0], False)
    p.back()
    p.click(options[-1] + "  ›")
    p.click(options[0], req("ai", "clear"))
    p.restore(base)
    # A long synthetic result must be readable on multiple pages and dismissible.
    p.data("text", "\n".join(f"line-{i:02}" for i in range(16)))
    p.text("line-00")
    p.click("下一页")
    p.text("line-07")
    p.click("下一页")
    p.text("line-15")
    p.click("上一页")
    p.text("line-07")
    p.back()
    p.restore(base)


def sheets(p):
    label = {
        "app_store": "已安装",
        "modelbest_update": "版本记录",
        "picoclaw": "常用问题",
        "maixhub": "本机模型",
    }[p.app]
    root = "root\tDemo\tOffline\n" + "\n".join(
        (label if i == 4 else f"Entry-{i}") + "\tDemo" for i in range(7)
    )
    p.data("sheet", root)
    base = p.state
    p.node("1 / 3")
    p.click("上一页", "")
    p.restore(base)
    p.click("下一页")
    second = p.state
    p.node("2 / 3")
    p.event(3, DRAW, 350, 220, -120, 0)
    p.node("3 / 3")
    p.click("上一页")
    p.restore(second)
    p.click(label, req("select", "4"))
    p.data("sheet", "page\tDemo\tOffline\nDetails\tOffline")
    p.text("Details")
    p.back(req("back"))
    p.data("sheet", root)
    p.restore(base)


def scope(p):
    p.frame()
    base = p.state
    p.click("查看模拟样图", req("sensor", "sample"))
    p.data("frame", "140 120 180 200 200 600 600 50 50 20 0")
    p.text("模拟数据")
    p.tap(218, 237, req("spot", "500 500"))
    p.data("spot", "demo-spot")
    p.text("demo-spot")
    p.freeze("定格", "恢复")
    active = p.state
    p.tap(520, 350)  # two 全屏 buttons on thermal160_camera
    p.text("模拟 · 点按恢复")
    p.back()
    p.restore(active)
    p.click("断开", req("sensor", "close"))
    p.restore(base)


def consent(p):
    p.data("vision", "ready")
    p.data("frame", "640 480 32\n1|subject|sample|off\n7 6 120 80 95 1")
    base = p.state
    p.tap(512, 421)
    p.node("长按确认")
    p.tap(512, 375, "")
    p.node("取消")
    p.back()
    p.restore(base)
    p.freeze("暂停", "继续预览")
    p.data("vision", "error")
    p.node("重试")
    p.data("vision", "ready")
    p.node("暂停")


def stream(p):
    if p.app == "rtmp_live":
        p.data("stream", "target\nexample.invalid")
    else:
        p.frame()
    sizes = ["640 × 480", "1280 × 720", "1920 × 1080", "2560 × 1440"]
    if p.app == "webrtc_stream":
        sizes.pop(0)
    for i, size in enumerate(sizes):
        p.click(size)
        p.node(sizes[(i + 1) % len(sizes)])
    base = p.state
    for _ in range(7):
        p.tap(425, 121)
    p.restore(base)
    p.click("检查推流设置")
    p.node("确认视频传输")
    p.click("长按开始传输", "")
    p.click("取消")
    p.restore(base)


def settings(p):
    p.frame()
    base = p.state
    p.click("显示", req("brightness", "read"))
    p.data("brightness", "73")
    p.text("73%")
    p.data("brightness", "101")
    p.text("设备未返回有效亮度")
    p.data("brightness", "64")
    p.text("64%")
    p.back()
    p.restore(base)
    p.click("下一页")
    p.click("关于", req("settings", "about"))
    p.node("关于")
    p.back()
    p.click("上一页")
    p.restore(base)


def camera(p):
    p.event(0, req("model", "camera"))
    p.data("frame", "25")
    base = p.state
    p.tap(555, 411)
    p.node("拍摄设置")
    p.tap(110, 125)
    p.node("画面尺寸")
    p.node("1920 × 1080", True)
    p.back()
    p.back()
    p.restore(base)
    p.tap(575, 125)
    p.click("3 秒")
    p.tap(575, 125)
    p.node("3 秒", True)
    p.click("立即拍摄")
    p.restore(base)
    p.tap(230, 413)
    p.text("开始录像")
    p.tap(90, 413)
    p.restore(base)
    p.freeze()


def photos(p):
    # This must be the first event. Rust drops both pending scan roots.
    p.data("single_capture", "1")
    base = p.state
    p.click("铺满屏幕")
    p.node("适应屏幕")
    p.tap(312, 200)
    p.verify(not p.nodes, "hidden controls")
    p.tap(312, 200)
    p.click("适应屏幕")
    p.restore(base)


def benchmark(p):
    p.frame()
    base = p.state
    p.click("NPU")
    p.node("NPU", True)
    p.click("开始测试")  # warning only
    p.node("确认运行")
    p.click("取消")
    p.node("NPU", True)
    p.click("CV")
    p.restore(base)
    p.click("测试历史", req("benchmark_history"))
    p.data("bench_history", "\n".join(f"{i}\tcv\tDay-{i}\t1\t100" for i in range(8)))
    p.click("下一页")
    p.text("Day-5")
    p.tap(270, 153, req("benchmark_record", "5"))
    p.data("bench_record", "5\tcv\t100\tDemo\n" + "\n".join(f"row-{i}\t42" for i in range(7)))
    p.text("row-0")
    p.click("下一页")
    p.text("row-6")
    p.back()
    p.text("Day-5")
    p.back()
    p.restore(base)


def scan(p):
    p.frame()
    base = p.state
    for mode in ("条形码", "TAG36H11", "二维码"):
        p.click(mode)
        p.node(mode, True)
    p.restore(base)
    p.click("开始扫描二维码", req("qr_start", "qr"))
    row = "\n15 0 0 320 0 320 240 0 240\n20 400 200 550 200 550 420 400 420"
    p.data("frame", "qr 8" + row)
    p.data("frame", "qr 7" + row, "")  # late frame
    p.click("查看结果", req("qr_lock", "8 0"))
    p.data("qr_state", "locked")
    p.click("下一项")
    p.click("显示原文", req("qr_view", "8 1"))
    p.data("qr_text", "0\n" + "\n".join(f"item-{i}" for i in range(8)))
    p.text("item-0")
    p.click("下一页")
    p.text("item-7")
    p.back(req("qr_hide"))
    p.node("显示原文")
    p.back(req("qr_stop"))
    p.restore(base)


def mouse(p):
    p.frame()
    base = p.state
    p.click("标准")
    p.click("连接 USB")
    p.click("长按允许", "")
    p.click("取消")
    p.click("快速")
    p.click("慢速")
    p.restore(base)


def http_share(p):
    p.data("addresses", "192.0.2.1\n192.0.2.2")
    base = p.state
    p.tap(200, 122)
    p.click("全部录像")
    p.node("全部录像", True)
    p.click("检查共享范围")
    p.node("确认只读共享")
    p.click("长按开始共享", "")
    p.click("取消")
    p.node("全部录像", True)
    p.click("交换目录")
    p.tap(200, 122)
    p.restore(base)


def monitor(p):
    metrics = "100 200 1 2 40 50 32 10:22 24 13 35"
    p.data("metrics", metrics)
    base = p.state
    p.tap(170, 150)
    p.text("分核")
    p.back()
    p.restore(base)
    p.click("切换设备", req("monitor", "off"))
    p.data("mode", "off")
    p.node("选择设备")
    p.data("fault", "missing")
    p.text("没有已保存地址")
    p.click("返回本机", req("monitor", "local"))
    p.data("mode", "local")
    p.data("metrics", metrics)
    p.restore(base)


def imu(p):
    p.data("sample", "10 0 0 1 0.1 0.2 -0.05 0 0 0 31")
    base = p.state
    first, second = "切换到设备坐标", "切换到镜头坐标"
    if not any(n[0] == first for n in p.nodes):
        first, second = second, first
    p.click(first)
    p.click("暂停显示")
    p.click("继续显示")
    p.click("校准")
    p.node("开始")
    p.back()
    p.click(second)
    p.restore(base)


def color(p):
    values = "20 80 -20 40 -10 30"
    p.data("color", values)
    p.click("L 下 20")
    base = p.state
    p.click("+", req("color_set", "0 21 80 -20 40 -10 30"))
    p.node("L 下 21", True)
    p.click("二值图", req("color_set", "1 21 80 -20 40 -10 30"))
    p.node("二值图", True)
    p.click("−", req("color_set", "1 " + values))
    p.click("二值图", req("color_set", "0 " + values))
    p.restore(base)
    p.freeze()


def training(p):
    p.data("frame", "640 480 24\n2 4 0 legacy 0 0.97\nClass 1")
    base = p.state
    for y, action in [(130, "class"), (204, "sample"), (275, "train")]:
        p.tap(510, y, req("learn_prepare", action))
        p.data("learning", "prepared")
        p.node("确认并保存")
        p.click("取消", req("learn_cancel"))
        p.restore(base)
    p.freeze()


def track(p):
    p.data("frame", "")
    base = p.state
    p.event(3, DRAW, 150, 160, 4, 6)
    p.restore(base)
    p.event(3, req("select", "80 80 160 160"), 265, 250, -110, -110)
    p.verify(p.state != base, "no tracking rectangle")
    p.click("重新选择", req("reset"))
    p.restore(base)
    p.freeze()


def gestures(p):
    p.data("frame", "320 224 15")
    base = p.state
    p.click("手势 · 14 类", req("freeze", "1"))
    p.click("精简 · 4 类", req("freeze", "0"))
    p.click("手势 · 4 类", req("freeze", "1"))
    p.click("完整 · 14 类", req("freeze", "0"))
    p.restore(base)
    p.freeze()


def counter(p):
    first = "320 225 12\n3\n88 950 10 140 20 20 20 113\n9 920 30 100 20 20 40 120"
    p.data("frame", first)
    p.text("向下通过  1")
    p.data("frame", first)
    p.text("向下通过  1")
    p.data("frame", "320 225 13\n2\n9 930 30 150 20 20 40 138")
    p.text("向下通过  2")
    base = p.state
    p.tap(205, 220)
    p.text("轻触显示轨迹")
    p.tap(205, 220)
    p.restore(base)
    p.freeze()


def vision(p):
    timing = "640 480 2200 4500 3300 10000 14500 1\n"
    frame = {
        "face_emotion": "320 240 12\n2 14 86 75|angry,30|disgust,10|fear,10|happy,830|neutral,80|sad,20|surprise,20",
        "face_landmarks": "640 480 22",
        "classifier": timing + "931|demo-class",
        "detector": timing + "100 90 30 70 931|demo-object",
    }.get(p.app, "320 224 40\n40 65 80 70 900 0 0|40 65 120 65 120 135 40 135|demo")
    p.data("frame", frame)
    base = p.state
    p.tap(220, 200)
    p.verify(p.state != base, "overlay unchanged")
    p.tap(220, 200)
    p.restore(base)
    p.click("暂停", req("freeze", "1"))
    frozen = p.state
    p.data("frame", frame, "")
    p.restore(frozen)
    p.click("继续", req("freeze", "0"))
    p.restore(base)
    if p.app == "yoloworld":
        p.click("学习目标", req("freeze", "1"))
        p.click("取消", req("world_cancel"))
        p.restore(base)
    p.data("vision", "error")
    p.node("重试")
    p.data("vision", "ready")
    p.data("frame", frame)
    p.node("暂停")


GROUPS = {
    studio: "local_chat local_vlm speech image_generation map_ocr_cam2 map_omni_cam2 map_vision_cam2 map_voxcpm_cam2",
    sheets: "app_store maixhub modelbest_update picoclaw",
    scope: "thermal_camera thermal160_camera thermal256_camera thermal256_night_vision tof_camera",
    consent: "face_recognizer face_tracking usb_hand_ctrl usb_pose_mario",
    stream: "rtmp_live rtsp_stream webrtc_stream",
    vision: "mono_depth_estimation human_pose human_pose_classifier yolo11_seg yolo_obb ocr hand_landmarks "
    "face_emotion face_landmarks classifier detector yoloworld",
    color: "find_blobs line_tracking",
    counter: "tracker_counter",
    track: "self_learn_tracker",
    training: "self_learn_classifier",
    gestures: "gesture_classifier",
    settings: "settings",
    photos: "photos",
    camera: "camera",
    benchmark: "benchmark",
    imu: "imu_ahrs",
    scan: "scan_qrcode",
    mouse: "mouse",
    http_share: "http_file_browser",
    monitor: "desktop_monitor",
}
CASES = {name: test for test, apps in GROUPS.items() for name in apps.split()}


def audit():
    repo = Path(__file__).resolve().parents[3]
    projects = repo / "apps"
    source = (repo / "frameworks/PineaSDK/build.py").read_text("utf8")
    ids = next(
        ast.literal_eval(a.value)
        for a in ast.parse(source).body
        if isinstance(a, ast.Assign) and any(getattr(t, "id", None) == "APPS" for t in a.targets)
    )
    check(set(ids) == set(CASES) and len(ids) == 51, "SDK/app coverage mismatch")
    for name in CASES:
        binary = (projects / name / "build/libapp.so").read_bytes()
        check(binary[:6] == b"\x7fELF\x02\x01" and binary[18:20] == b"\xb7\0", name + " ELF")
        check(all(symbol.encode() + b"\0" in binary for symbol in ABI), name + " ABI")
    return {"stage": "static-only", "arm64_libraries": len(ids), "families": len(GROUPS)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--installed", action="store_true")
    mode.add_argument("--audit", action="store_true")
    parser.add_argument("--apps", help="comma-separated reviewed app IDs, installed mode only")
    args = parser.parse_args()
    check(len(CASES) == sum(len(s.split()) for s in GROUPS.values()) == 51, "case registry")
    if args.audit:
        check(args.apps is None, "use --installed for a subset")
        print(json.dumps(audit()))
        return 0
    check(sys.platform == "linux" and c.sizeof(P) == 8, "ARM64 Linux only")
    root = Path("/opt/pineacam/apps16").resolve(strict=True)
    names = args.apps.split(",") if args.apps is not None else sorted(CASES)
    check(set(names) <= set(CASES) and len(set(names)) == len(names), "unreviewed or repeated app")
    totals = dict(steps=0, inputs=0, requests=0, checks=0, frames=0)
    failed = []
    for name in names:
        page = None
        row = {"app": name, "case": CASES[name].__name__, "ok": False}
        try:
            path = (root / name / "libapp.so").resolve(strict=True)
            check(path.parent == root / name, "unexpected library path")
            row["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            page = Page(name, path)
            with page:
                CASES[name](page)
                page.verify(page.inputs >= 4 and len(page.states) >= 3, "insufficient transitions")
                page.back("home")
            row["ok"] = True
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"
            row["event"] = page.last if page else "load"
            failed.append(name)
        if page:
            row["states"] = len(page.states)
            for k in totals:
                row[k] = getattr(page, k)
                totals[k] += row[k]
        print(json.dumps(row, ensure_ascii=False), flush=True)
    print(
        json.dumps(
            dict(
                stage="offscreen-rust",
                attempted=len(names),
                passed=len(names) - len(failed),
                failed=failed,
                **totals,
            )
        )
    )
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
